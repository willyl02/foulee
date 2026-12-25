// La clé de secours des copies envoyées sur le Google Drive (admin-drive.js). Elle naît ici, dans le navigateur de l'administrateur,
// et n'en sort que dans le fichier qu'il range chez lui : le serveur ne reçoit que l'autre moitié, celle qui ferme (« age1… »).
// Même écriture que relais/cadenas.py : le format « age » (Bech32, BIP 173).
const ALPHABET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l";
const PUBLIC = "age", SECRET = "age-secret-key-";
const PKCS8 = [0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x04, 0x22, 0x04, 0x20];   // l'enveloppe d'une clé X25519
const HELP = "https://github.com/willyl02/foulee#le-serveur-a-disparu--tout-remettre";   // le jour où ce serveur ne répond plus
const TOO_OLD = "Ce navigateur est trop ancien pour créer la clé. Mets-le à jour, ou ouvre cette page dans un autre.";

function checksum(values) {
  let total = 1;
  for (const value of values) {
    const top = total >>> 25;
    total = ((total & 0x1ffffff) << 5) ^ value;
    [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3].forEach((factor, bit) => { if ((top >>> bit) & 1) total ^= factor; });
  }
  return total;
}
const spread = (name) => [...[...name].map((c) => c.charCodeAt(0) >> 5), 0, ...[...name].map((c) => c.charCodeAt(0) & 31)];

function regroup(data, size, into, pad) {
  let held = 0, bits = 0;
  const out = [];
  for (const value of data) {
    held = (held << size) | value; bits += size;
    while (bits >= into) { bits -= into; out.push((held >> bits) & ((1 << into) - 1)); }
    held &= (1 << bits) - 1;
  }
  if (pad) { if (bits) out.push((held << (into - bits)) & ((1 << into) - 1)); return out; }
  return bits >= size || held ? null : out;
}

function write(name, raw) {
  const words = regroup(raw, 8, 5, true);
  const total = checksum([...spread(name), ...words, 0, 0, 0, 0, 0, 0]) ^ 1;
  return `${name}1${[...words, ...[5, 4, 3, 2, 1, 0].map((i) => (total >>> (5 * i)) & 31)].map((w) => ALPHABET[w]).join("")}`;
}

function read(name, text) {
  if (text !== text.toLowerCase() && text !== text.toUpperCase()) return null;
  const low = text.toLowerCase();
  if (!low.startsWith(`${name}1`)) return null;
  const words = [...low.slice(name.length + 1)].map((c) => ALPHABET.indexOf(c));
  if (words.length < 6 || words.includes(-1) || checksum([...spread(name), ...words]) !== 1) return null;
  const raw = regroup(words.slice(0, -6), 5, 8, false);
  return raw?.length === 32 ? Uint8Array.from(raw) : null;
}

const bytes = (base64url) => Uint8Array.from(atob(base64url.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

/** Une clé neuve : { secrete, publique }. */
export async function createKey() {
  let pair;
  try { pair = await crypto.subtle.generateKey({ name: "X25519" }, true, ["deriveBits"]); } catch { throw new Error(TOO_OLD); }
  const { d, x } = await crypto.subtle.exportKey("jwk", pair.privateKey);
  return { secrete: write(SECRET, bytes(d)).toUpperCase(), publique: write(PUBLIC, bytes(x)) };
}

/** La clé trouvée dans ce que l'on colle : elle seule, ou le fichier entier. */
export function findKey(text) {
  const found = String(text ?? "").match(/age-secret-key-1[0-9a-z]+/i)?.[0];
  return found && read(SECRET, found) ? found.toUpperCase() : null;
}

/** L'autre moitié d'une clé, celle que le serveur connaît (null : ce n'est pas une clé, ou il en manque un bout). */
export async function publicHalf(text) {
  const key = findKey(text);
  if (!key) return null;
  try {
    const imported = await crypto.subtle.importKey("pkcs8", Uint8Array.from([...PKCS8, ...read(SECRET, key)]), { name: "X25519" }, true, ["deriveBits"]);
    return write(PUBLIC, bytes((await crypto.subtle.exportKey("jwk", imported)).x));
  } catch { throw new Error(TOO_OLD); }
}

/** Le fichier à ranger. Les lignes « # » sont des commentaires pour le programme « age », qui lit donc le fichier tel quel. */
export function keyFile(key, day, site) {
  return `# Clé de secours de Foulée (${site}), créée le ${day}
#
# Elle ouvre les copies de sauvegarde envoyées chaque nuit sur ton Google Drive. Sans elle, personne ne peut les lire, toi compris :
# range-la à deux endroits (gestionnaire de mots de passe, clé USB, feuille imprimée), mais ni sur le serveur, ni dans ce compte Google.
# Ne l'envoie à personne : avec elle et ton Drive, on lirait les données de tout le club.
#
${key.secrete}
#
# Pour s'en servir, sur le serveur : sudo foulee relais drive restaurer
# Le serveur a disparu ? La marche à suivre : ${HELP}
# Sans Foulée, avec le programme « age » (age-encryption.org) : age -d -i ce-fichier.txt -o copie.zip NOM.zip.age
`;
}
