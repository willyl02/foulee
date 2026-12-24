#!/usr/bin/env bash
# Installe le moteur des parcours sur le serveur du relais (en root) : BRouter, un programme libre qui relie des points par
# les chemins d'OpenStreetMap, et ses cartes. Foulée s'en sert pour la page « Parcours » ; sans lui, tout le reste marche.
#
#   sudo bash installer-parcours.sh              installe, ou met à jour, avec les cartes de toute la France si la place
#                                                le permet (sinon : le quart nord-est, Paris compris)
#   sudo bash installer-parcours.sh --region     seulement le quart nord-est
#   sudo bash installer-parcours.sh --cartes     rafraîchit les cartes (se fait seul chaque mois)
#   sudo bash installer-parcours.sh --retirer    enlève le moteur et ses cartes (les parcours des membres restent)
#   … --configurer                               refait les réglages (appelé par chaque mise à jour de Foulée)
#
# Le moteur tourne sous son propre utilisateur, sans accès aux données de Foulée, et n'écoute que la machine elle-même.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP=/opt/foulee-parcours
MAPS=/var/lib/foulee-parcours/cartes
ENV_FILE=/etc/default/foulee
UNITS=/etc/systemd/system
PORT=17777
VERSION=1.7.10
SHA256=023fec3ba997758e8cd7ab9e1bae52e962af3f00b57683e3de86b84ffad01532
ARCHIVE="https://github.com/abrensch/brouter/releases/download/v$VERSION/brouter-$VERSION.zip"
SOURCE="https://brouter.de/brouter/segments4"
FIRST=(E0_N45)                                              # 0 à 5° est, 45 à 50° nord : Paris, Reims, Dijon, Lyon
FRANCE=(E0_N50 W5_N45 E5_N45 E0_N40 W5_N40 E5_N40)          # le Nord, l'Ouest, l'Est, le Sud, la Corse
SPARE_MB=5000                                               # la place qu'on laisse toujours libre sur le disque
CHANGED=0

step() { printf '\n\033[1;36m%s\033[0m\n' "$*"; }
say() { printf '%s\n' "$*"; }
fail() { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
free_mb() { df -Pm "$MAPS" | awk 'NR==2 {print $4}'; }

# Une carte : seulement si elle a changé, et jamais à la place de l'ancienne avant d'être entière
fetch_map() {
    local name="$1.rd5" new="$MAPS/$1.rd5.nouvelle" code
    local -a since=()
    if [[ -f "$MAPS/$name" ]]; then since=(-z "$MAPS/$name"); fi
    if ! code=$(curl -fL --retry 3 --retry-delay 10 -sS -R -o "$new" -w '%{http_code}' "${since[@]}" "$SOURCE/$name"); then
        rm -f "$new"; say "  $1 : pas téléchargée (le site des cartes ne répond pas)."; return 1
    fi
    if [[ "$code" == 304 || ! -s "$new" ]]; then
        rm -f "$new"; say "  $1 : déjà à jour."; return 0
    fi
    if (( $(stat -c %s "$new") < 1000000 )); then
        rm -f "$new"; say "  $1 : fichier incomplet, l'ancienne carte reste."; return 1
    fi
    chmod 0644 "$new"; mv -f "$new" "$MAPS/$name"; CHANGED=1
    say "  $1 : $(( $(stat -c %s "$MAPS/$name") / 1000000 )) Mo."
}

# region : le quart nord-est ; france : le reste aussi, tant qu'il y a la place ; presentes : celles déjà là
fetch_maps() {
    local tile file
    for tile in "${FIRST[@]}"; do
        fetch_map "$tile" || [[ -f "$MAPS/$tile.rd5" ]] || fail "La carte de la région n'a pas pu être téléchargée : réessaie plus tard."
    done
    if [[ "$1" == france ]]; then
        for tile in "${FRANCE[@]}"; do
            if [[ ! -f "$MAPS/$tile.rd5" ]] && (( $(free_mb) < SPARE_MB )); then
                say "  $tile : laissée de côté, il resterait moins de $((SPARE_MB / 1000)) Go libres."
                continue
            fi
            fetch_map "$tile" || true
        done
    elif [[ "$1" == presentes ]]; then
        for file in "$MAPS"/*.rd5; do
            tile=$(basename "$file" .rd5)
            if [[ " ${FIRST[*]} " != *" $tile "* ]]; then fetch_map "$tile" || true; fi
        done
    fi
}

configure() {
    local file="$UNITS/foulee-parcours.service" again=0 unit
    unit="[Unit]
Description=Foulée : moteur des parcours (BRouter)
After=network.target

[Service]
User=foulee-parcours
Group=foulee-parcours
WorkingDirectory=$APP
Environment=HOME=$APP
ExecStart=/usr/bin/java -Xmx384M -Xms64M -DmaxRunningTime=20 -cp $APP/brouter.jar btools.server.RouteServer $MAPS $APP/profils $APP/aucun $PORT 2 127.0.0.1
Restart=always
RestartSec=5
# son journal recopie chaque question, donc le départ des membres : on ne le garde pas
StandardOutput=null
StandardError=journal
MemoryMax=700M
# si la machine manque de mémoire, c'est lui qui s'arrête (et redémarre), pas Foulée
OOMScoreAdjust=500
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
InaccessiblePaths=-/var/lib/foulee
IPAddressDeny=any
IPAddressAllow=localhost

[Install]
WantedBy=multi-user.target"
    install -d -m 0755 "$APP/profils"
    if [[ ! -f "$file" || "$(cat "$file")" != "$unit" ]]; then printf '%s\n' "$unit" > "$file"; again=1; fi
    if ! cmp -s "$ROOT/foulee/parcours/foulee.brf" "$APP/profils/foulee.brf"; then
        install -m 0644 "$ROOT/foulee/parcours/foulee.brf" "$APP/profils/foulee.brf"; again=1
    fi
    cat > "$UNITS/foulee-parcours-cartes.service" <<EOF
[Unit]
Description=Foulée : cartes des parcours, une fois par mois
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/bash $ROOT/scripts/installer-parcours.sh --cartes
TimeoutStartSec=2h
EOF
    cat > "$UNITS/foulee-parcours-cartes.timer" <<EOF
[Unit]
Description=Foulée : cartes des parcours, chaque mois

[Timer]
OnCalendar=*-*-06 03:20
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now foulee-parcours.service foulee-parcours-cartes.timer >/dev/null 2>&1
    if (( again )); then systemctl restart foulee-parcours.service; fi
}

[[ $EUID -eq 0 ]] || fail "Lance ce script en root : sudo bash $0"
MODE="${1:-}"
case "$MODE" in
    ""|--region|--cartes|--retirer|--configurer) ;;
    *) fail "Option inconnue : $MODE (elles sont expliquées au début du script)." ;;
esac

if [[ "$MODE" == --configurer ]]; then
    if [[ -f "$APP/brouter.jar" ]]; then configure; fi      # pas installé : rien à faire
    exit 0
fi
if [[ "$MODE" == --retirer ]]; then
    systemctl disable --now foulee-parcours.service foulee-parcours-cartes.timer >/dev/null 2>&1 || true
    rm -f "$UNITS"/foulee-parcours.service "$UNITS"/foulee-parcours-cartes.{service,timer}
    systemctl daemon-reload
    rm -rf /opt/foulee-parcours /var/lib/foulee-parcours
    sed -i '/^FOULEE_PARCOURS=/d' "$ENV_FILE"
    systemctl restart foulee-relais.service
    say "Le moteur des parcours est enlevé. Les parcours et les zones des membres restent dans leur espace."
    exit 0
fi
if [[ "$MODE" == --cartes ]]; then
    [[ -f "$APP/brouter.jar" ]] || fail "Le moteur n'est pas installé."
    fetch_maps presentes
    if (( CHANGED )); then systemctl restart foulee-parcours.service; fi
    exit 0
fi

[[ -f "$ENV_FILE" ]] || fail "Le relais n'est pas installé sur cette machine (installer-relais.sh d'abord)."
printf '\n\033[1m=== Le moteur des parcours ===\033[0m\n'
memory_left() { awk '/^MemAvailable:/ {print int($2 / 1000)}' /proc/meminfo; }
# Sur une machine trop juste, c'est Foulée elle-même qui ralentirait : autant le savoir avant de rien installer
if [[ ! -f "$APP/brouter.jar" ]]; then
    (( $(memory_left) >= 900 )) || fail "Il ne reste que $(memory_left) Mo de mémoire sur cette machine, et le moteur peut en prendre 700. Rien n'est installé."
    DISK_LEFT=$(df -Pm /var/lib | awk 'NR==2 {print $4}')
    (( DISK_LEFT >= SPARE_MB )) || fail "Il ne reste que $DISK_LEFT Mo de disque sur cette machine, trop peu pour les cartes. Rien n'est installé."
fi

step "1/4  Java et les outils"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq default-jre-headless curl unzip >/dev/null
say "$(/usr/bin/java -version 2>&1 | head -n 1)"
if ! id -u foulee-parcours >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --home-dir "$APP" --shell /usr/sbin/nologin foulee-parcours
fi
install -d -m 0755 "$APP" "$APP/profils" /var/lib/foulee-parcours "$MAPS"

step "2/4  BRouter $VERSION"
if [[ -f "$APP/brouter.jar" && "$(cat "$APP/version" 2>/dev/null)" == "$VERSION" ]]; then
    say "Déjà là."
else
    TMP=$(mktemp -d)
    trap 'rm -rf "$TMP"' EXIT
    curl -fL --retry 3 -sS -o "$TMP/brouter.zip" "$ARCHIVE" || fail "BRouter n'a pas pu être téléchargé depuis GitHub."
    echo "$SHA256  $TMP/brouter.zip" | sha256sum -c --quiet - || fail "L'archive de BRouter n'est pas celle attendue : rien n'est installé."
    unzip -q "$TMP/brouter.zip" "brouter-$VERSION/brouter-$VERSION-all.jar" "brouter-$VERSION/profiles2/lookups.dat" -d "$TMP"
    install -m 0644 "$TMP/brouter-$VERSION/brouter-$VERSION-all.jar" "$APP/brouter.jar"
    install -m 0644 "$TMP/brouter-$VERSION/profiles2/lookups.dat" "$APP/profils/lookups.dat"
    echo "$VERSION" > "$APP/version"
    say "Installé (archive vérifiée)."
fi

step "3/4  Les cartes (quelques minutes, selon la connexion)"
if [[ "$MODE" == --region ]]; then fetch_maps region; else fetch_maps france; fi
say "Place prise : $(du -sh "$MAPS" | cut -f1). Libre sur le disque : $(( $(free_mb) / 1000 )) Go."

step "4/4  Le service"
configure
systemctl restart foulee-parcours.service
grep -q '^FOULEE_PARCOURS=' "$ENV_FILE" || echo "FOULEE_PARCOURS=http://127.0.0.1:$PORT" >> "$ENV_FILE"
TRY="http://127.0.0.1:$PORT/brouter?lonlats=4.0317,49.2583|4.0520,49.2400&profile=foulee&alternativeidx=0&format=geojson"
OK=""
for _ in $(seq 1 30); do
    if curl -gfs -m 20 -o /dev/null "$TRY"; then OK=1; break; fi
    sleep 1
done
[[ -n "$OK" ]] || fail "Le moteur ne répond pas : journalctl -u foulee-parcours -n 30"
SECONDS_TAKEN=$(curl -gfs -m 20 -o /dev/null -w '%{time_total}' "$TRY")
MEMORY=$(systemctl show foulee-parcours -p MemoryCurrent --value)
[[ "$MEMORY" =~ ^[0-9]+$ ]] || MEMORY=0
say "Il répond : un trajet d'essai en $SECONDS_TAKEN s, $((MEMORY / 1000000)) Mo de mémoire. Encore libres sur la machine : $(memory_left) Mo."
systemctl restart foulee-relais.service

printf "\n\033[1;32m=== C'est prêt ===\033[0m\n"
say "Ouvre Foulée : « Parcours » est dans ton menu (à toi seul pour l'instant)."
say "Pour l'ouvrir aux testeurs ou à tous : page /admin, rubrique « Bêta et version »."
