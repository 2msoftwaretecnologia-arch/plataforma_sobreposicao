// Apresentação pública (analysis/landing.html): antes e depois das imagens.
// O <input type=range> cobre a cena (arrastar, toque e teclado) e só move o
// corte (--pos); os botões trocam o ano da imagem antiga.
document.querySelectorAll("[data-compare]").forEach((compare) => {
  const stage = compare.querySelector(".lp-compare-stage");
  const range = stage.querySelector("input[type=range]");
  const before = stage.querySelector("[data-before]");
  const label = stage.querySelector("[data-before-label]");

  range.addEventListener("input", () => {
    stage.style.setProperty("--pos", `${range.value}%`);
  });

  compare.querySelectorAll("button[data-src]").forEach((button) => {
    button.addEventListener("click", () => {
      compare.querySelectorAll("button[data-src]").forEach((other) => {
        const on = other === button;
        other.classList.toggle("is-on", on);
        other.setAttribute("aria-pressed", on ? "true" : "false");
      });
      before.src = button.dataset.src;
      label.textContent = button.dataset.label;
    });
  });
});
