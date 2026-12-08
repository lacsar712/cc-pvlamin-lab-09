/* 光伏层压台 · 边框封装 */
(function () {
  const api = "/api/frames";
  const title = "边框封装";
  async function refresh() {
    const rows = await PV.get(api);
    PV.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await PV.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    const q = await PV.get(api + "/merge_queue");
    const items = q.items || [];
    const box = document.getElementById("merge-box");
    if (box) {
      box.innerHTML = items.length
        ? items.map((r) => {
            const chip = r.locked
              ? '<span class="chip warn">报废锁·不可签</span>'
              : '<span class="chip ok">可签</span>';
            return `<div>${chip} ${r.frame_no} · ${r.batch_no} · seal_mm=${r.seal_mm} <span class="muted">${r.lock_reason || ""}</span></div>`;
          }).join("")
        : '<span class="chip ok">合并队列暂无记录</span>';
    }
  }
  function bind() {
    PV.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => PV.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await PV.post(api, body);
        PV.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { PV.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await PV.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        PV.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { PV.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await PV.boot(title); await refresh(); }
      catch (e) { PV.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
