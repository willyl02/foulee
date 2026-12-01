// Foulée en ligne : Réglages → Application → Version bêta. Un seul serveur pour tous : la « bêta » d'un compte, ce
// sont les nouveautés que l'administrateur réserve aux testeurs (relais/service.py). L'administrateur voit le choix de
// chacun dans la liste des comptes ; il est toujours testeur lui-même.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";

export function betaOnlinePanel(box, boot, { toast, refresh }) {
  const online = boot.en_ligne || {};
  const admin = Boolean(online.compte?.admin);
  let on = Boolean(online.testeur);
  const paint = () => {
    const tests = online.en_test || [];
    const server = online.canal === "beta" ? "la version bêta" : "la version stable";
    box.innerHTML = `
      <div class="inline-actions"><label class="switch"><input type="checkbox" data-beta ${on ? "checked" : ""} ${admin ? "disabled" : ""}>
        <span>${on ? "Je reçois les nouveautés en test" : "Je reste sur la version stable"}</span></label></div>
      <p class="hint">${admin ? "Administrateur : tu vois toujours les nouveautés en test." : on
        ? "Tu vois les nouveautés avant tout le monde, quand l'administrateur en propose à l'essai. Elles peuvent encore bouger : dis-nous ce que tu en penses (« Un bug, une idée ? »)."
        : "Tu ne vois que ce qui est ouvert à tous. Coche pour essayer les nouveautés avant les autres."}</p>
      <p class="computed">${icon("info")}<span>${tests.length
        ? `En test en ce moment : ${tests.map((t) => `<b>${F.escape(t)}</b>`).join(", ")}.`
        : "Aucune nouveauté en test en ce moment : la case prendra effet à la prochaine."}
        Foulée en ligne suit ${server} : le même serveur pour tous, choisi par l'administrateur.</span></p>`;
    box.querySelector("[data-beta]")?.addEventListener("change", async (e) => {
      const wanted = e.target.checked;
      try {
        const res = await api.put("/api/en-ligne/beta", { beta: wanted });
        on = res.beta; online.testeur = res.beta;
        toast?.(on ? "C'est noté : tu recevras les nouveautés en test." : "C'est noté : tu restes sur la version stable.");
        paint();
        refresh?.();
      } catch (err) { e.target.checked = !wanted; toast?.(err.message, true); }
    });
  };
  paint();
}
