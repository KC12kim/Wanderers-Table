/* Themed replacement for the browser's alert() / confirm() popups.
 *
 *   await notify("Email updated successfully.", "success");
 *   notify("Network error. Please try again.");          // type defaults to "error"
 *   if (await confirmBox("Delete this item?")) { ... }
 *
 * Types: "success", "error", "info". Both functions return a Promise.
 */
(function () {
    const css = `
.nt-overlay{position:fixed;inset:0;z-index:100000;display:flex;align-items:center;justify-content:center;
  padding:20px;background:rgba(5,17,40,.65);backdrop-filter:blur(3px);animation:nt-fade .18s ease-out}
.nt-box{width:100%;max-width:400px;background:#fff;border-radius:18px;padding:30px 28px 24px;text-align:center;
  box-shadow:0 18px 45px rgba(0,0,0,.35);border-top:5px solid var(--nt-accent);animation:nt-pop .22s ease-out;
  font-family:'Segoe UI',Tahoma,Geneva,Verdana,sans-serif}
.nt-icon{width:58px;height:58px;margin:0 auto 14px;border-radius:50%;display:flex;align-items:center;
  justify-content:center;font-size:28px;font-weight:700;color:var(--nt-accent);background:var(--nt-soft)}
.nt-title{margin:0 0 8px;font-size:20px;font-weight:700;color:#051128}
.nt-msg{margin:0;font-size:15px;line-height:1.5;color:#3a4560;word-wrap:break-word}
.nt-btns{display:flex;gap:10px;justify-content:center;margin-top:24px}
.nt-btn{min-width:110px;padding:10px 22px;border:none;border-radius:10px;font-size:15px;font-weight:600;
  cursor:pointer;transition:transform .1s,filter .15s}
.nt-btn:hover{filter:brightness(1.12)}
.nt-btn:active{transform:scale(.97)}
.nt-btn:focus-visible{outline:3px solid #fff1a6;outline-offset:2px}
.nt-ok{background:#051128;color:#fff1a6}
.nt-cancel{background:#e9ebf0;color:#051128}
.nt-success{--nt-accent:#2e9d5b;--nt-soft:#e3f5ea}
.nt-error{--nt-accent:#c5534b;--nt-soft:#fbe7e5}
.nt-info{--nt-accent:#d28a30;--nt-soft:#fdf1e2}
@keyframes nt-fade{from{opacity:0}to{opacity:1}}
@keyframes nt-pop{from{transform:scale(.88);opacity:0}to{transform:scale(1);opacity:1}}`;

    const style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);

    const PRESETS = {
        success: { icon: "✓", title: "Success" },
        error: { icon: "!", title: "Something went wrong" },
        info: { icon: "i", title: "Notice" },
    };

    function open(message, { type = "info", title, confirm = false, okText, cancelText } = {}) {
        const preset = PRESETS[type] || PRESETS.info;
        return new Promise((resolve) => {
            const overlay = document.createElement("div");
            overlay.className = `nt-overlay nt-${type in PRESETS ? type : "info"}`;
            overlay.innerHTML = `
                <div class="nt-box" role="alertdialog" aria-modal="true" aria-labelledby="nt-title" aria-describedby="nt-msg">
                    <div class="nt-icon" aria-hidden="true"></div>
                    <h3 class="nt-title" id="nt-title"></h3>
                    <p class="nt-msg" id="nt-msg"></p>
                    <div class="nt-btns">
                        ${confirm ? '<button type="button" class="nt-btn nt-cancel"></button>' : ""}
                        <button type="button" class="nt-btn nt-ok"></button>
                    </div>
                </div>`;
            // textContent keeps server messages from being read as HTML
            overlay.querySelector(".nt-icon").textContent = preset.icon;
            overlay.querySelector(".nt-title").textContent = title || preset.title;
            overlay.querySelector(".nt-msg").textContent = String(message ?? "");
            const ok = overlay.querySelector(".nt-ok");
            ok.textContent = okText || "OK";
            const cancel = overlay.querySelector(".nt-cancel");
            if (cancel) cancel.textContent = cancelText || "Cancel";

            const previous = document.activeElement;
            const done = (result) => {
                document.removeEventListener("keydown", onKey, true);
                overlay.remove();
                if (previous && previous.focus) previous.focus();
                resolve(result);
            };
            const onKey = (e) => {
                if (e.key === "Escape") { e.preventDefault(); done(false); }
                else if (e.key === "Enter") { e.preventDefault(); done(document.activeElement !== cancel); }
                else if (e.key === "Tab" && cancel) {
                    e.preventDefault();
                    (document.activeElement === ok ? cancel : ok).focus();
                }
            };

            ok.addEventListener("click", () => done(true));
            if (cancel) cancel.addEventListener("click", () => done(false));
            overlay.addEventListener("click", (e) => { if (e.target === overlay && !confirm) done(true); });
            document.addEventListener("keydown", onKey, true);

            document.body.appendChild(overlay);
            ok.focus();
        });
    }

    window.notify = (message, type = "error", options = {}) => open(message, { ...options, type });
    window.confirmBox = (message, options = {}) =>
        open(message, { type: "info", title: "Are you sure?", okText: "Yes", ...options, confirm: true });
})();
