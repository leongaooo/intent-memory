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
    dim: getComputedStyle(doc).getPropertyValue("--line").trim() || "#232d47",
    cool: "#c3d2f0",  // 淡蓝白
    ice: "#9fd8e8",   // 淡青
    blue: "#7e97c9"   // 灰蓝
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

    const count = quiet ? Math.round((w * h) / 16000) : Math.round((w * h) / 7500);
    const total = Math.max(18, Math.min(count, quiet ? 54 : 96));
    nodes = [];
    dust = [];
    blocks = collectBlocks();

    // 几个疏密不一的引力簇，按画布留白铺开；右侧上下两簇吃满右半幅，左右两簇压在文字区下做氛围
    const clusters = [
      { x: w * 0.74, y: h * 0.34, s: 0.34 },
      { x: w * 0.82, y: h * 0.74, s: 0.28 },
      { x: w * 0.22, y: h * 0.26, s: 0.24 },
      { x: w * 0.24, y: h * 0.74, s: 0.24 }
    ];

    // 宽屏系数：屏幕越宽，主星越大、骨干连接越多越强；1280 宽为基准
    const wScale = Math.max(0.85, Math.min(1.35, w / 1280));

    // 主节点：右侧留白偏上锚点，大范围游走；冷白蓝星核 + 呼吸柔辉，只沿真实连接方向出线
    nodes.push({
      x: w * 0.74, y: h * 0.34, r: 5.5 * wScale, kind: "lime", depth: 2, wScale,
      bx: w * 0.74, by: h * 0.34, phase: Math.random() * Math.PI * 2,
      phase2: Math.random() * Math.PI * 2,
      drift: 0.00035, ampX: 60, ampY: 42, fade: 0, fadePhase: 0, linked: false, bend: 1
    });

    for (let i = 0; i < total; i++) {
      const depthRoll = Math.random();
      const depth = depthRoll < 0.5 ? 0 : depthRoll < 0.85 ? 1 : 2;
      const sizeRoll = Math.random();
      const r = depth === 0 ? 1.0 + Math.random() * 0.6
        : depth === 1 ? 1.5 + Math.random() * 0.8
        : 1.9 + Math.random() * 1.0;
      // 冷色多色相：远层灰蓝，中近层淡青/淡蓝白/灰蓝交错，不混紫
      const kind = depth === 0
        ? (Math.random() < 0.5 ? "dim" : "blue")
        : depth === 1
          ? (Math.random() < 0.5 ? "teal" : "ice")
          : ["teal", "ice", "cool", "blue"][Math.floor(Math.random() * 4)];
      // 近层约四分之一直接撒到右半幅留白，把右侧空位铺满；其余成簇分布
      let nx, ny;
      if (depth === 2 && Math.random() < 0.25) {
        nx = w * (0.58 + Math.random() * 0.38);
        ny = h * (0.12 + Math.random() * 0.76);
      } else {
        const c = clusters[Math.floor(Math.random() * clusters.length)];
        nx = c.x + (Math.random() - 0.5) * w * c.s;
        ny = c.y + (Math.random() - 0.5) * h * c.s;
      }
      // 近层节点近三分之一画成细环，少量画小方块，打破全实心圆点的节奏
      const ring = depth > 0 && Math.random() < 0.30;
      const square = depth === 2 && Math.random() < 0.15;
      const ampX = depth === 0 ? 18 : depth === 1 ? 26 : 30;
      const ampY = depth === 0 ? 12 : depth === 1 ? 18 : 20;
      nodes.push({
        x: nx, y: ny, r, kind, depth, ring, square,
        bx: nx, by: ny, phase: Math.random() * Math.PI * 2,
        phase2: Math.random() * Math.PI * 2,
        drift: (0.0003 + Math.random() * 0.0005) * (depth === 0 ? 0.7 : depth === 2 ? 1.3 : 1),
        ampX, ampY,
        // 流光各自独立的速度与起点，避免出发/回来时刻齐步走
        spd: 0.0006 + Math.random() * 0.0007, off: Math.random(),
        // 约三分之一节点带明灭相位，若隐若现
        fade: Math.random() < 0.33 ? 0.35 + Math.random() * 0.65 : 0,
        fadePhase: Math.random() * Math.PI * 2, linked: false,
        bend: Math.random() < 0.5 ? -1 : 1
      });
    }

    // 密布星尘：极小不连线，缓慢闪烁；少量稍亮的远星拉出远近层次
    const dustCount = Math.round(total * 2.6);
    for (let i = 0; i < dustCount; i++) {
      const dx = Math.random() * w, dy = Math.random() * h;
      const bright = Math.random() < 0.18;
      dust.push({
        bx: dx, by: dy, x: dx, y: dy,
        r: bright ? 0.9 + Math.random() * 0.4 : 0.5 + Math.random() * 0.4,
        bright,
        phase: Math.random() * Math.PI * 2,
        drift: 0.0002 + Math.random() * 0.0004,
        amp: 10 + Math.random() * 10
      });
    }

    // 背景雾化层：冷青 / 灰蓝为主，一团淡青贴着主节点锚点，缓慢漂移呼吸
    const mistDefs = [
      { x: 0.20, y: 0.30, r: 0.52, c: palette.line, a: 0.045, ph: 0 },
      { x: 0.82, y: 0.74, r: 0.50, c: palette.ice, a: 0.034, ph: 2 },
      { x: 0.74, y: 0.34, r: 0.34, c: palette.ice, a: 0.020, ph: 4 },
      { x: 0.15, y: 0.82, r: 0.42, c: palette.line, a: 0.034, ph: 1 },
      { x: 0.50, y: 0.55, r: 0.70, c: palette.cool, a: 0.022, ph: 3 },
      { x: 0.62, y: 0.40, r: 0.55, c: palette.blue, a: 0.020, ph: 5 }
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

  function hexRGB(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function hexA(hex, alpha) {
    const [r, g, b] = hexRGB(hex);
    return `rgba(${r},${g},${b},${alpha})`;
  }
  function mixHex(h1, h2, p) {
    const a = hexRGB(h1), b = hexRGB(h2);
    const r = Math.round(a[0] + (b[0] - a[0]) * p);
    const g = Math.round(a[1] + (b[1] - a[1]) * p);
    const bl = Math.round(a[2] + (b[2] - a[2]) * p);
    return `rgb(${r},${g},${bl})`;
  }
  function nodeColor(kind, alpha) {
    const base = palette[kind];
    return base.startsWith("#") ? hexA(base, alpha) : base;
  }
  function nodeHex(n) { return palette[n.kind]; }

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
    const wScale = Math.max(0.85, Math.min(1.35, w / 1280));
    const linkDist = (quiet ? 210 : 270) * Math.min(1.15, w / 1280);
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

    // 星尘：极淡、不连线，缓慢明灭；稍亮的远星分层提亮
    for (const d of dust) {
      const base = d.bright ? 0.22 : 0.09;
      const a = (flowing
        ? base * (0.7 + 0.3 * (0.5 + 0.5 * Math.sin(t * 0.001 + d.phase)))
        : base) * shadeAt(d.x, d.y);
      ctx.fillStyle = nodeColor(d.bright ? "cool" : "dim", a);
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
        const wave = flowing ? 0.13 + 0.05 * Math.sin(t * 0.002 + i * 0.7 + j) : 0.15;
        const fall = Math.pow(1 - d / linkDist, 1.5);
        const shade = shadeAt((a.x + b.x) / 2, (a.y + b.y) / 2);
        const alpha = Math.max(0, fall * wave * shade);
        const A = { x: a.x + ox(a), y: a.y + oy(a) };
        const B = { x: b.x + ox(b), y: b.y + oy(b) };
        const c = curveCtrl(A.x, A.y, B.x, B.y, (a.bend + b.bend) / 2, t, i * 0.7 + j, flowing);
        ctx.strokeStyle = mixHex(nodeHex(a), nodeHex(b), 0.5);
        ctx.globalAlpha = alpha;
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        ctx.moveTo(A.x, A.y);
        ctx.quadraticCurveTo(c.x, c.y, B.x, B.y);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    }

    // 主节点放射骨干：只连最近的几颗，虚线流动 + 沿骨干游走的光点；被连节点提亮呼应
    if (lime) {
      for (const n of nodes) n.linked = false;
      const breathe = flowing ? 0.85 + 0.15 * Math.sin(t * 0.0012) : 1;
      const spokeTarget = Math.round((quiet ? 6 : 12) * Math.min(1.25, w / 1280));
      const spokes = nodes
        .filter(n => n !== lime)
        .map(n => ({ n, d: Math.hypot(n.x - lime.x, n.y - lime.y) }))
        .sort((p, q) => p.d - q.d)
        .slice(0, spokeTarget);

      for (let k = 0; k < spokes.length; k++) {
        const { n, d } = spokes[k];
        n.linked = true;
        const shade = shadeAt(n.x, n.y);
        const alpha = Math.max(0.32, Math.max(0.45, 0.62 - d / 700) * breathe) * wScale * shade;
        const P0 = { x: lime.x + ox(lime), y: lime.y + oy(lime) };
        const P1 = { x: n.x + ox(n), y: n.y + oy(n) };
        const C = curveCtrl(P0.x, P0.y, P1.x, P1.y, n.bend, t, k * 0.9, flowing);

        // 骨干弧线：颜色由主节点向邻链节点过渡，整体压低透明
        ctx.strokeStyle = mixHex(palette.cool, nodeHex(n), 0.5);
        ctx.globalAlpha = alpha;
        ctx.lineWidth = 1.2;
        ctx.setLineDash(flowing ? [5, 12] : []);
        ctx.lineDashOffset = flowing ? -t * 0.05 : 0;
        ctx.beginPath();
        ctx.moveTo(P0.x, P0.y);
        ctx.quadraticCurveTo(C.x, C.y, P1.x, P1.y);
        ctx.stroke();
        ctx.globalAlpha = 1;
        ctx.setLineDash([]);

        // 流光光点：各骨干独立速度与起点，单向循环、两端淡出，不再齐步往返
        if (flowing) {
          const p = (t * n.spd + n.off) % 1;
          const fade = Math.sin(p * Math.PI);
          const gp = quad(P0, C, P1, p);

          // 身后两段渐隐余辉，淡蓝白，边缘柔和
          const tails = [[0.16, 7], [0.08, 5]];
          for (const [back, tr] of tails) {
            const tp = Math.max(0, p - back);
            const tail = quad(P0, C, P1, tp);
            const ta = fade * (0.16 - back * 0.8);
            const tg = ctx.createRadialGradient(tail.x, tail.y, 0, tail.x, tail.y, tr);
            tg.addColorStop(0, hexA(palette.cool, ta));
            tg.addColorStop(1, hexA(palette.cool, 0));
            ctx.fillStyle = tg;
            ctx.beginPath(); ctx.arc(tail.x, tail.y, tr, 0, Math.PI * 2); ctx.fill();
          }

          // 主光点：小而柔，压暗不刺眼
          const glow = ctx.createRadialGradient(gp.x, gp.y, 0, gp.x, gp.y, 10);
          glow.addColorStop(0, hexA(palette.cool, 0.30 * fade));
          glow.addColorStop(1, hexA(palette.cool, 0));
          ctx.fillStyle = glow;
          ctx.beginPath(); ctx.arc(gp.x, gp.y, 10, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = hexA(palette.cool, 0.55 * fade);
          ctx.beginPath(); ctx.arc(gp.x, gp.y, 1.6, 0, Math.PI * 2); ctx.fill();
        }
      }
    }

    // 节点：按景深分层，基线亮度 + 呼吸 + 若隐若现的明灭；被骨干连接的节点提亮呼应
    for (const n of nodes) {
      const x = n.x + ox(n), y = n.y + oy(n);
      const color = palette[n.kind];

      if (n.kind === "lime") {
        // 主节点：冷白蓝星核 + 柔辉 + 三颗绕轨卫星；向外的线只来自骨干连接
        const core = palette.cool;
        const pulse = flowing ? Math.sin(t * 0.0012) : 0;
        const rr = n.r + pulse * 0.6;
        const glowR = (60 + pulse * 8) * n.wScale;

        const glow = ctx.createRadialGradient(x, y, 0, x, y, glowR);
        glow.addColorStop(0, hexA(core, 0.22));
        glow.addColorStop(0.5, hexA(core, 0.07));
        glow.addColorStop(1, hexA(core, 0));
        ctx.fillStyle = glow;
        ctx.beginPath(); ctx.arc(x, y, glowR, 0, Math.PI * 2); ctx.fill();

        const inner = ctx.createRadialGradient(x, y, 0, x, y, rr * 2.2);
        inner.addColorStop(0, hexA(core, 0.30));
        inner.addColorStop(1, hexA(core, 0));
        ctx.fillStyle = inner;
        ctx.beginPath(); ctx.arc(x, y, rr * 2.2, 0, Math.PI * 2); ctx.fill();

        // 三颗卫星分层绕轨、正反交错，压暗成淡青小点
        if (flowing) {
          for (let s = 0; s < 3; s++) {
            const sa = t * 0.0012 * (s % 2 ? -1 : 1) + s * (Math.PI * 2 / 3);
            const sr = (22 + s * 6) * n.wScale;
            const sx = x + Math.cos(sa) * sr;
            const sy = y + Math.sin(sa) * sr * 0.8;
            const sg = ctx.createRadialGradient(sx, sy, 0, sx, sy, 5);
            sg.addColorStop(0, hexA(palette.ice, 0.25));
            sg.addColorStop(1, hexA(palette.ice, 0));
            ctx.fillStyle = sg;
            ctx.beginPath(); ctx.arc(sx, sy, 5, 0, Math.PI * 2); ctx.fill();
            ctx.fillStyle = hexA(palette.ice, 0.6);
            ctx.beginPath(); ctx.arc(sx, sy, 1.4, 0, Math.PI * 2); ctx.fill();
          }
        }

        ctx.fillStyle = hexA(core, 0.92);
        ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = "rgba(236,239,247,0.18)";
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.arc(x, y, rr + 1.5, 0, Math.PI * 2); ctx.stroke();
      } else {
        const baseA = n.depth === 0 ? 0.42 : n.depth === 1 ? 0.6 : 0.78;
        const breathe = flowing ? 0.72 + 0.28 * Math.sin(t * 0.0012 + n.phase) : 0.9;
        const fade = n.fade ? (0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 0.0006 + n.fadePhase))) : 1;
        const shade = shadeAt(x, y);
        const alpha = Math.min(1, baseA * breathe * fade * (n.linked ? 1.38 : 1)) * shade;
        const rr = n.r * (n.linked ? 1.30 : 1);
        const haloR = rr * (n.depth === 2 ? 5 : 4);
        const haloA = (flowing ? 0.14 + 0.06 * Math.sin(t * 0.0015 + n.phase) : 0.18) * fade * (n.linked ? 1.50 : 1) * shade;
        const halo = ctx.createRadialGradient(x, y, 0, x, y, haloR);
        halo.addColorStop(0, nodeColor(n.kind, haloA));
        halo.addColorStop(0.6, nodeColor(n.kind, haloA * 0.4));
        halo.addColorStop(1, nodeColor(n.kind, 0));
        ctx.fillStyle = halo;
        ctx.beginPath(); ctx.arc(x, y, haloR, 0, Math.PI * 2); ctx.fill();

        if (n.square) {
          // 少量小方块星标，呼应深空网络图的节点形态
          const s = rr * 1.4;
          ctx.fillStyle = nodeColor(n.kind, alpha);
          ctx.fillRect(x - s / 2, y - s / 2, s, s);
        } else if (n.ring) {
          ctx.strokeStyle = nodeColor(n.kind, alpha);
          ctx.lineWidth = 1.1;
          ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.stroke();
          ctx.fillStyle = nodeColor(n.kind, alpha * 0.10);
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
      const ax = n.ampX || 26, ay = n.ampY || 18;
      // 双频叠加：轨迹是 Lissajous 式的自然漂移，不重复单调
      n.x = n.bx + Math.sin(t * n.drift + n.phase) * ax
        + Math.sin(t * n.drift * 1.7 + n.phase2) * ax * 0.65;
      n.y = n.by + Math.cos(t * n.drift * 0.8 + n.phase) * ay
        + Math.cos(t * n.drift * 1.5 + n.phase2) * ay * 0.65;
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
