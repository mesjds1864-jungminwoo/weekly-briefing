(() => {
  const el = id => document.getElementById(id);
  const old = el("old");
  if (old && Date.now() - Date.parse(old.dataset.date + "T00:00:00+09:00") >= 12 * 86400000) old.hidden = false;
  const zoom = on => {
    document.documentElement.classList.toggle("large", on);
    el("zoom").setAttribute("aria-pressed", String(on));
    el("zoom").textContent = on ? "기본 글씨" : "큰 글씨";
  };
  try { zoom(localStorage.getItem("large-text") === "1"); } catch {}
  el("zoom").onclick = () => {
    const on = !document.documentElement.classList.contains("large");
    zoom(on);
    try { localStorage.setItem("large-text", on ? "1" : "0"); } catch {}
  };
  el("print").onclick = () => window.print();
  const show = id => {
    el(id).open = true;
    el(id).querySelector("summary").focus({preventScroll:true});
    el(id).scrollIntoView({block:"start"});
  };
  const indicator = el("indicator");
  indicator.onchange = () => {
    for (const p of document.querySelectorAll('[id^="trend-"]')) p.hidden = p.id !== "trend-" + indicator.value;
  };
  document.querySelectorAll("[data-open]").forEach(b => b.onclick = () => {
    indicator.value = b.dataset.open;
    indicator.onchange();
    show("trends");
  });
  document.querySelectorAll("[data-jump]").forEach(b => b.onclick = () => show(b.dataset.jump));
  document.querySelectorAll("[data-q]").forEach(b => b.onclick = async () => {
    const p = el(b.dataset.q);
    try {
      await navigator.clipboard.writeText(p.textContent);
      b.textContent = "복사했어요";
    } catch {
      const r = document.createRange();
      r.selectNodeContents(p);
      const s = getSelection();
      s.removeAllRanges();
      s.addRange(r);
      b.textContent = "선택한 글을 길게 눌러 복사하세요";
    }
  });
})();
