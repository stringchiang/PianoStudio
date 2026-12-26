/* PianoStudio Guide Presenter Overlay — injected during automated video capture. */
(() => {
  if (window.__psGuideOverlay) return;

  const style = document.createElement("style");
  style.id = "ps-guide-overlay-style";
  style.textContent = `
    #ps-guide-layer {
      position: fixed;
      inset: 0;
      pointer-events: none;
      z-index: 99999;
      font-family: "Microsoft JhengHei", "Segoe UI", sans-serif;
    }
    #ps-guide-cursor {
      position: fixed;
      left: 0;
      top: 0;
      width: 24px;
      height: 24px;
      margin-left: -12px;
      margin-top: -12px;
      border-radius: 999px;
      background: rgba(56, 189, 248, 0.35);
      border: 2.5px solid #38bdf8;
      box-shadow: 0 0 14px rgba(56, 189, 248, 0.85);
      transition: transform 0.42s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.2s ease;
      transform: translate3d(-100px, -100px, 0);
      opacity: 0;
    }
    .ps-guide-ripple {
      position: fixed;
      width: 18px;
      height: 18px;
      margin-left: -9px;
      margin-top: -9px;
      border-radius: 999px;
      border: 3px solid #38bdf8;
      animation: psGuideRipple 0.55s ease-out forwards;
    }
    @keyframes psGuideRipple {
      0% { transform: scale(0.8); opacity: 0.95; }
      100% { transform: scale(3.6); opacity: 0; }
    }
    #ps-guide-highlight {
      position: fixed;
      border: 3px solid #38bdf8;
      border-radius: 10px;
      box-shadow: 0 0 0 4px rgba(56, 189, 248, 0.2), 0 0 22px rgba(56, 189, 248, 0.55);
      transition: all 0.25s ease;
      opacity: 0;
    }
    #ps-guide-label {
      position: fixed;
      background: rgba(15, 23, 42, 0.94);
      color: #f8fafc;
      border: 1.5px solid #38bdf8;
      border-radius: 999px;
      padding: 6px 14px;
      font-size: 16px;
      font-weight: 700;
      letter-spacing: 0.02em;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55);
      white-space: nowrap;
      opacity: 0;
      transition: opacity 0.2s ease;
    }
    #ps-guide-chapter {
      position: fixed;
      top: 12px;
      left: 16px;
      background: rgba(15, 23, 42, 0.9);
      color: #e0f2fe;
      border: 1px solid rgba(56, 189, 248, 0.6);
      border-radius: 999px;
      padding: 6px 14px;
      font-size: 14px;
      font-weight: 700;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.45);
      display: none;
    }
    #ps-guide-mode {
      position: fixed;
      top: 12px;
      right: 16px;
      background: rgba(15, 23, 42, 0.92);
      color: #fef08a;
      border: 1.5px solid rgba(250, 204, 21, 0.75);
      border-radius: 999px;
      padding: 6px 15px;
      font-size: 15px;
      font-weight: 700;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.45);
      display: none;
    }
    #ps-guide-flash {
      position: fixed;
      inset: 0;
      background: #ff00ff;
      z-index: 100000;
      display: none;
    }
  `;
  document.head.appendChild(style);

  const layer = document.createElement("div");
  layer.id = "ps-guide-layer";
  layer.innerHTML = `
    <div id="ps-guide-highlight"></div>
    <div id="ps-guide-label"></div>
    <div id="ps-guide-chapter"></div>
    <div id="ps-guide-mode"></div>
    <div id="ps-guide-cursor"></div>
    <div id="ps-guide-flash"></div>
  `;
  document.body.appendChild(layer);

  const cursor = document.getElementById("ps-guide-cursor");
  const highlight = document.getElementById("ps-guide-highlight");
  const label = document.getElementById("ps-guide-label");
  const chapter = document.getElementById("ps-guide-chapter");
  const mode = document.getElementById("ps-guide-mode");
  const flash = document.getElementById("ps-guide-flash");

  window.__psGuideOverlay = {
    moveCursor(x, y) {
      cursor.style.opacity = "1";
      cursor.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    },
    ripple(x, y) {
      const el = document.createElement("div");
      el.className = "ps-guide-ripple";
      el.style.left = `${x}px`;
      el.style.top = `${y}px`;
      layer.appendChild(el);
      setTimeout(() => el.remove(), 600);
    },
    highlightRect(rect, text) {
      const pad = 6;
      highlight.style.left = `${Math.max(0, rect.x - pad)}px`;
      highlight.style.top = `${Math.max(0, rect.y - pad)}px`;
      highlight.style.width = `${rect.width + pad * 2}px`;
      highlight.style.height = `${rect.height + pad * 2}px`;
      highlight.style.opacity = "1";
      if (text) {
        label.textContent = text;
        const top = rect.y + rect.height + 16 < window.innerHeight - 48
          ? rect.y + rect.height + 14
          : Math.max(8, rect.y - 46);
        const left = Math.max(12, Math.min(window.innerWidth - 360, rect.x));
        label.style.top = `${top}px`;
        label.style.left = `${left}px`;
        label.style.opacity = "1";
      } else {
        label.style.opacity = "0";
      }
    },
    clearHighlight() {
      highlight.style.opacity = "0";
      label.style.opacity = "0";
    },
    setChapter(text) {
      if (!text) {
        chapter.style.display = "none";
      } else {
        chapter.textContent = text;
        chapter.style.display = "block";
      }
    },
    setMode(text) {
      if (!text) {
        mode.style.display = "none";
      } else {
        mode.textContent = text;
        mode.style.display = "block";
      }
    },
    setFlash(on) {
      flash.style.display = on ? "block" : "none";
    },
  };
})();
