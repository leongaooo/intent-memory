/* 记忆星图背景：轻量 Canvas 节点网络 + 流动光效。
   - 无脚本 / 降级：页面 CSS 径向渐变兜底，文字与内容完整可读。
   - prefers-reduced-motion / ?calm=1 / no-motion：只画一帧静态星图。
   - body[data-stars="quiet"]：减少节点密度，用于文章 / 评测 / 视频 / 体验页。
   - 氛围：远近景深分层、节点缓慢明灭、背景雾化层与稀疏星尘，连线压暗以突出骨干。 */
(function () {
  const root = document.body;
  const doc = document.documentElement;
  const calm = /[?&]calm=1(?:&|$)/.test(location.search) ||
    window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
    doc.classList.contains("no-motion");

  const palette = {
    teal: getComputedStyle(doc).getPropertyValue("--teal").trim() || "#5eead4",
    lime: getComputedStyle(doc).getPropertyValue("--lime").trim() || "#c9ff3d",
    line: getComputedStyle(doc).getPropertyValue("--line-hi").trim() || "#354263",
    dim: getComputedStyle(doc).getPropertyValue("--line").trim() || "#232d47"
  };

  const canvas = document.createElement("canvas");
  canvas.setAttribute("aria-hidden", "true");
  canvas.style.cssText =
    "position:fixed;inset:0;z-index:0;pointer-events:none;width:100%;height:100%;";
  root.prepend(canvas);
  const ctx = canvas.getContext("2d");

  let w = 0, h = 0, dpr = 1, nodes = [], dust = [], mists = [], blocks = [], raf = 0, booted = false;
  const quiet = root.dataset.stars === "quiet";
  const mouse = { x: 0, y: 0 };

  function build() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = window.innerWidth || 1280;
    h = window.innerHeight || 720;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const count = quiet ? Math.round((w * h) / 18000) : Math.round((w * h) / 9000);
    const total = Math.max(18, Math.min(count, quiet ? 46 : 82));
    nodes = [];
    dust = [];
    blocks = collectBlocks();

    // 几个疏密不一的引力簇，节点成簇分布而不是全屏均匀撒
    const clusters = [
      { x: w * 0.72, y: h * 0.32, s: 0.20 },
      { x: w * 0.24, y: h * 0.28, s: 0.26 },
      { x: w * 0.26, y: h * 0.72, s: 0.24 },
      { x: w * 0.80, y: h * 0.74, s: 0.22 }
    ];

    // 主节点：右侧偏上锚点，缓慢游走；lime 实心圆点 + 呼吸柔辉，只沿真实连接方向出线
    nodes.push({
      x: w * 0.72, y: h * 0.32, r: 7, kind: "lime", depth: 2,
      bx: w * 0.72, by: h * 0.32, phase: Math.random() * Math.PI * 2,
      phase2: Math.random() * Math.PI * 2,
      drift: 0.00035, ampX: 36, ampY: 26, fade: 0, fadePhase: 0, linked: false, bend: 1
    });

    for (let i = 0; i < total; i++) {
      const depthRoll = Math.random();
      const depth = depthRoll < 0.5 ? 0 : depthRoll < 0.85 ? 1 : 2;
      const sizeRoll = Math.random();
      const r = depth === 0 ? 1.0 + Math.random() * 0.6
        : depth === 1 ? 1.5 + Math.random() * 0.8
        : 1.9 + Math.random() * 1.0;
      // 配色收敛：远层灰蓝，中近层统一冷青，不再混入紫
      const kind = depth === 0 ? "dim" : "teal";
      const c = clusters[Math.floor(Math.random() * clusters.length)];
      const nx = c.x + (Math.random() - 0.5) * w * c.s;
      const ny = c.y + (Math.random() - 0.5) * h * c.s;
      // 近层节点近三分之一画成细环，打破全实心圆点的节奏
      const ring = depth > 0 && Math.random() < 0.35;
      nodes.push({
        x: nx, y: ny, r, kind, depth, ring,
        bx: nx, by: ny, phase: Math.random() * Math.PI * 2,
        phase2: Math.random() * Math.PI * 2,
        drift: (0.0003 + Math.random() * 0.0005) * (depth === 0 ? 0.7 : depth === 2 ? 1.3 : 1),
        // 约三分之一节点带明灭相位，若隐若现
        fade: Math.random() < 0.33 ? 0.35 + Math.random() * 0.65 : 0,
        fadePhase: Math.random() * Math.PI * 2, linked: false,
        bend: Math.random() < 0.5 ? -1 : 1
      });
    }

    // 稀疏星尘：极小、不连线，缓慢闪烁
    const dustCount = Math.round(total * 1.2);
    for (let i = 0; i < dustCount; i++) {
      const dx = Math.random() * w, dy = Math.random() * h;
      dust.push({
        bx: dx, by: dy, x: dx, y: dy,
        r: 0.6 + Math.random() * 0.4,
        phase: Math.random() * Math.PI * 2,
        drift: 0.0002 + Math.random() * 0.0004,
        amp: 6 + Math.random() * 8
      });
    }

    // 背景雾化层：冷青 / 灰蓝为主，一团淡 lime 贴着主节点锚点，缓慢漂移呼吸
    const mistDefs = [
      { x: 0.20, y: 0.30, r: 0.50, c: palette.line, a: 0.050, ph: 0 },
      { x: 0.80, y: 0.70, r: 0.45, c: palette.teal, a: 0.040, ph: 2 },
      { x: 0.72, y: 0.32, r: 0.38, c: palette.lime, a: 0.030, ph: 4 },
      { x: 0.15, y: 0.82, r: 0.40, c: palette.line, a: 0.040, ph: 1 }
    ];
    mists = mistDefs.map(m => ({
      bx: m.x * w, by: m.y * h, r: m.r * Math.max(w, h),
      c: m.c, a: m.a, ph: m.ph, dx: (Math.random() - 0.5) * 40, dy: (Math.random() - 0.5) * 30
    }));
  }

  // 前景内容块矩形：落在其中的星点/连线压暗，保证文字可读；版心两侧留白保持亮
  function collectBlocks() {
    const sel = "header, .opening, .content, .decision, .modes, .cta, .connect, .trial, .setup, .verify, .outcome, figure, .guide, footer, .links";
    const out = [];
    try {
      for (const el of document.querySelectorAll(sel)) {
        const r = el.getBoundingClientRect();
        if (r.width < 24 || r.height < 24) continue;
        out.push({ x: r.left, y: r.top, w: r.width, h: r.height });
      }
    } catch (e) { /* 选择器兜底：无遮挡区 */ }
    return out;
  }
  function shadeAt(x, y) {
    for (const b of blocks) {
      if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) return 0.3;
    }
    return 1;
  }

  function hexA(hex, alpha) {
    const n = parseInt(hex.slice(1), 16);
    const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return `rgba(${r},${g},${b},${alpha})`;
  }
  function nodeColor(kind, alpha) {
    const base = palette[kind];
    return base.startsWith("#") ? hexA(base, alpha) : base;
  }

  // 二次贝塞尔控制点：中点沿法向偏移，偏移随时间轻微摆动，线条成弧不走直
  function curveCtrl(ax, ay, bx, by, bend, t, seed, flowing) {
    const mx = (ax + bx) / 2, my = (ay + by) / 2;
    const dx = bx - ax, dy = by - ay;
    const len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len, ny = dx / len;
    const sway = flowing ? 0.5 + 0.5 * Math.sin(t * 0.001 + seed) : 0.5;
    const off = bend * len * 0.32 * (0.3 + 0.7 * sway);
    return { x: mx + nx * off, y: my + ny * off };
  }
  function quad(p0, c, p1, p) {
    const q = 1 - p;
    return {
      x: q * q * p0.x + 2 * q * p * c.x + p * p * p1.x,
      y: q * q * p0.y + 2 * q * p * c.y + p * p * p1.y
    };
  }

  function draw(t) {
    ctx.clearRect(0, 0, w, h);
    const linkDist = quiet ? 200 : 245;
    const px = mouse.x, py = mouse.y;
    const ox = (n) => px * (n.kind === "lime" ? 18 : 9);
    const oy = (n) => py * (n.kind === "lime" ? 18 : 9);
    const flowing = !calm;

    // 背景雾团：最底层，缓慢漂移 + 明暗呼吸
    for (const m of mists) {
      const mx = m.bx + (flowing ? Math.sin(t * 0.0003 + m.ph) * m.dx : 0);
      const my = m.by + (flowing ? Math.cos(t * 0.00025 + m.ph) * m.dy : 0);
      const breathe = flowing ? 0.8 + 0.2 * Math.sin(t * 0.0005 + m.ph) : 1;
      const shade = 0.6 + 0.4 * shadeAt(mx, my);
      const g = ctx.createRadialGradient(mx, my, 0, mx, my, m.r);
      g.addColorStop(0, hexA(m.c, m.a * breathe * shade));
      g.addColorStop(1, hexA(m.c, 0));
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(mx, my, m.r, 0, Math.PI * 2); ctx.fill();
    }

    // 星尘：极淡、不连线，缓慢明灭
    for (const d of dust) {
      const a = (flowing
        ? 0.10 + 0.10 * (0.5 + 0.5 * Math.sin(t * 0.001 + d.phase))
        : 0.12) * shadeAt(d.x, d.y);
      ctx.fillStyle = nodeColor("dim", a);
      ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2); ctx.fill();
    }

    const lime = nodes.find(n => n.kind === "lime");

    // 普通邻近连线：弧线，整体压暗，亮度随时间轻微脉动，随距离陡降
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        const dx = a.x - b.x, dy = a.y - b.y;
        const d = Math.hypot(dx, dy);
        if (d > linkDist) continue;
        const wave = flowing ? 0.26 + 0.10 * Math.sin(t * 0.002 + i * 0.7 + j) : 0.30;
        const fall = Math.pow(1 - d / linkDist, 1.6);
        const shade = shadeAt((a.x + b.x) / 2, (a.y + b.y) / 2);
        const alpha = Math.max(0, fall * wave * shade);
        const A = { x: a.x + ox(a), y: a.y + oy(a) };
        const B = { x: b.x + ox(b), y: b.y + oy(b) };
        const c = curveCtrl(A.x, A.y, B.x, B.y, (a.bend + b.bend) / 2, t, i * 0.7 + j, flowing);
        ctx.strokeStyle = hexA(palette.line, alpha);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(A.x, A.y);
        ctx.quadraticCurveTo(c.x, c.y, B.x, B.y);
        ctx.stroke();
      }
    }

    // 主节点放射骨干：只连最近的几颗，虚线流动 + 沿骨干游走的光点；被连节点提亮呼应
    if (lime) {
      for (const n of nodes) n.linked = false;
      const breathe = flowing ? 0.85 + 0.15 * Math.sin(t * 0.0012) : 1;
      const spokes = nodes
        .filter(n => n !== lime)
        .map(n => ({ n, d: Math.hypot(n.x - lime.x, n.y - lime.y) }))
        .sort((p, q) => p.d - q.d)
        .slice(0, quiet ? 6 : 10);

      for (let k = 0; k < spokes.length; k++) {
        const { n, d } = spokes[k];
        n.linked = true;
        const shade = shadeAt(n.x, n.y);
        const alpha = Math.max(0.28, Math.max(0.35, 0.62 - d / 600) * breathe) * shade;
        const P0 = { x: lime.x + ox(lime), y: lime.y + oy(lime) };
        const P1 = { x: n.x + ox(n), y: n.y + oy(n) };
        const C = curveCtrl(P0.x, P0.y, P1.x, P1.y, n.bend, t, k * 0.9, flowing);
        const ang = Math.atan2(P1.y - P0.y, P1.x - P0.x);

        // 骨干弧线
        ctx.strokeStyle = hexA(palette.teal, alpha);
        ctx.lineWidth = 1.25;
        ctx.setLineDash(flowing ? [5, 12] : []);
        ctx.lineDashOffset = flowing ? -t * 0.05 : 0;
        ctx.beginPath();
        ctx.moveTo(P0.x, P0.y);
        ctx.quadraticCurveTo(C.x, C.y, P1.x, P1.y);
        ctx.stroke();
        ctx.setLineDash([]);

        // 主节点端：只沿真实连接方向出一小段短芒；没连上的方向不伸线
        const rayLen = 15 * breathe;
        ctx.strokeStyle = hexA(palette.lime, 0.5 * breathe);
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        ctx.moveTo(P0.x + Math.cos(ang) * lime.r, P0.y + Math.sin(ang) * lime.r);
        ctx.lineTo(P0.x + Math.cos(ang) * (lime.r + rayLen), P0.y + Math.sin(ang) * (lime.r + rayLen));
        ctx.stroke();

        // 游走光点：沿骨干弧线往返，身后带两段渐隐拖尾
        if (flowing) {
          const phase = k * 0.17;
          const p = 0.5 - 0.5 * Math.cos(t * 0.001 + phase);
          const fade = Math.sin(p * Math.PI);
          for (const back of [0.14, 0.07]) {
            const tp = Math.max(0, p - back);
            const tail = quad(P0, C, P1, tp);
            const ta = fade * (0.28 - back);
            const tg = ctx.createRadialGradient(tail.x, tail.y, 0, tail.x, tail.y, 7);
            tg.addColorStop(0, hexA(palette.lime, ta));
            tg.addColorStop(1, hexA(palette.lime, 0));
            ctx.fillStyle = tg;
            ctx.beginPath(); ctx.arc(tail.x, tail.y, 7, 0, Math.PI * 2); ctx.fill();
          }
          const gp = quad(P0, C, P1, p);
          const glow = ctx.createRadialGradient(gp.x, gp.y, 0, gp.x, gp.y, 13);
          glow.addColorStop(0, hexA(palette.lime, 0.75 * fade));
          glow.addColorStop(1, hexA(palette.lime, 0));
          ctx.fillStyle = glow;
          ctx.beginPath(); ctx.arc(gp.x, gp.y, 13, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = hexA(palette.lime, 0.95 * fade);
          ctx.beginPath(); ctx.arc(gp.x, gp.y, 2.0, 0, Math.PI * 2); ctx.fill();
        }
      }
    }

    // 节点：按景深分层，基线亮度 + 呼吸 + 若隐若现的明灭；被骨干连接的节点提亮呼应
    for (const n of nodes) {
      const x = n.x + ox(n), y = n.y + oy(n);
      const color = palette[n.kind];

      if (n.kind === "lime") {
        // 主节点：脉动实心圆点 + 双层柔辉 + 两颗绕轨卫星；向外的线只来自骨干连接
        const pulse = flowing ? Math.sin(t * 0.0012) : 0;
        const rr = n.r + pulse * 0.9;
        const glowR = 74 + pulse * 10;

        const glow = ctx.createRadialGradient(x, y, 0, x, y, glowR);
        glow.addColorStop(0, hexA(color, 0.42));
        glow.addColorStop(0.45, hexA(color, 0.13));
        glow.addColorStop(1, hexA(color, 0));
        ctx.fillStyle = glow;
        ctx.beginPath(); ctx.arc(x, y, glowR, 0, Math.PI * 2); ctx.fill();

        const inner = ctx.createRadialGradient(x, y, 0, x, y, rr * 2.4);
        inner.addColorStop(0, hexA(color, 0.5));
        inner.addColorStop(1, hexA(color, 0));
        ctx.fillStyle = inner;
        ctx.beginPath(); ctx.arc(x, y, rr * 2.4, 0, Math.PI * 2); ctx.fill();

        // 两颗卫星反向绕轨，增强中心动感
        if (flowing) {
          for (let s = 0; s < 2; s++) {
            const sa = t * 0.0012 * (s ? -1 : 1) + s * Math.PI;
            const sr = 24 + s * 9;
            const sx = x + Math.cos(sa) * sr;
            const sy = y + Math.sin(sa) * sr * 0.8;
            const sg = ctx.createRadialGradient(sx, sy, 0, sx, sy, 6);
            sg.addColorStop(0, hexA(palette.teal, 0.4));
            sg.addColorStop(1, hexA(palette.teal, 0));
            ctx.fillStyle = sg;
            ctx.beginPath(); ctx.arc(sx, sy, 6, 0, Math.PI * 2); ctx.fill();
            ctx.fillStyle = hexA(palette.teal, 0.85);
            ctx.beginPath(); ctx.arc(sx, sy, 1.6, 0, Math.PI * 2); ctx.fill();
          }
        }

        ctx.fillStyle = hexA(color, 1);
        ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = "rgba(236,239,247,0.22)";
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.arc(x, y, rr + 1.5, 0, Math.PI * 2); ctx.stroke();
      } else {
        const baseA = n.depth === 0 ? 0.5 : n.depth === 1 ? 0.7 : 0.9;
        const breathe = flowing ? 0.72 + 0.28 * Math.sin(t * 0.0012 + n.phase) : 0.9;
        const fade = n.fade ? (0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 0.0006 + n.fadePhase))) : 1;
        const shade = shadeAt(x, y);
        const alpha = Math.min(1, baseA * breathe * fade * (n.linked ? 1.25 : 1)) * shade;
        const rr = n.r * (n.linked ? 1.25 : 1);
        const haloR = rr * (n.depth === 2 ? 4 : 3.5);
        const haloA = (flowing ? 0.20 + 0.10 * Math.sin(t * 0.0015 + n.phase) : 0.26) * fade * (n.linked ? 1.5 : 1) * shade;
        const halo = ctx.createRadialGradient(x, y, 0, x, y, haloR);
        halo.addColorStop(0, nodeColor(n.kind, haloA));
        halo.addColorStop(1, nodeColor(n.kind, 0));
        ctx.fillStyle = halo;
        ctx.beginPath(); ctx.arc(x, y, haloR, 0, Math.PI * 2); ctx.fill();

        if (n.ring) {
          ctx.strokeStyle = nodeColor(n.kind, alpha);
          ctx.lineWidth = 1.2;
          ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.stroke();
          ctx.fillStyle = nodeColor(n.kind, alpha * 0.12);
          ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.fill();
        } else {
          ctx.fillStyle = nodeColor(n.kind, alpha);
          ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.fill();
        }
      }
    }
  }

  function tick(t) {
    for (const n of nodes) {
      if (calm) break;
      const ax = n.ampX || 16, ay = n.ampY || 12;
      // 双频叠加：轨迹是 Lissajous 式的自然漂移，不重复单调
      n.x = n.bx + Math.sin(t * n.drift + n.phase) * ax
        + Math.sin(t * n.drift * 1.7 + n.phase2) * ax * 0.5;
      n.y = n.by + Math.cos(t * n.drift * 0.8 + n.phase) * ay
        + Math.cos(t * n.drift * 1.5 + n.phase2) * ay * 0.5;
    }
    for (const d of dust) {
      if (calm) break;
      d.x = d.bx + Math.sin(t * d.drift + d.phase) * d.amp;
      d.y = d.by + Math.cos(t * d.drift * 0.8 + d.phase) * d.amp * 0.8;
    }
    draw(t);
    if (!calm) raf = requestAnimationFrame(tick);
  }

  function onResize() { build(); if (calm) draw(0); }

  window.addEventListener("resize", onResize);
  let scrollQueued = false;
  window.addEventListener("scroll", () => {
    if (scrollQueued) return;
    scrollQueued = true;
    requestAnimationFrame(() => { blocks = collectBlocks(); scrollQueued = false; });
  }, { passive: true });
  window.addEventListener("mousemove", (e) => {
    mouse.x = e.clientX / w - 0.5;
    mouse.y = e.clientY / h - 0.5;
  }, { passive: true });

  build();
  draw(0); // 先同步铺一帧静态底图：即使 raf 被节流/不触发，星图也可见

  requestAnimationFrame(() => { booted = true; });
  setTimeout(() => {
    if (calm || doc.classList.contains("no-motion")) return;
    if (booted) raf = requestAnimationFrame(tick);
  }, 60);
})();
