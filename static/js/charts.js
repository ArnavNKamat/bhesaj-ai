// BHESAJ - Local, CSP-compliant Responsive Canvas Chart Renderers

(function () {
  "use strict";

  var tooltipEl = null;
  var resizeTimer = null;
  var medAbortController = null;
  var containerObserver = null;
  var observedContainers = [];

  function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function getThemePalette() {
    var styles = getComputedStyle(document.documentElement);
    function token(name, fallback) {
      var val = styles.getPropertyValue(name);
      return val ? val.trim() : fallback;
    }
    return {
      surface: token("--bg-surface", "#ffffff"),
      text: token("--chart-text", "#1e293b"),
      strong: token("--chart-strong", "#0f172a"),
      muted: token("--chart-muted", "#64748b"),
      grid: token("--chart-grid", "#e2e8f0"),
      track: token("--chart-track", "#f1f5f9"),
      neutral: token("--chart-neutral", "#94a3b8"),
      teal: token("--teal-600", "#0d9488"),
      tealDark: token("--teal-700", "#0f766e"),
      amber: token("--amber-600", "#d97706"),
      red: token("--red-600", "#dc2626"),
      redDark: token("--red-700", "#b91c1c"),
      orange: token("--orange-600", "#ea580c"),
      blue: token("--blue-600", "#0284c7")
    };
  }

  function fitText(ctx, text, maxWidth) {
    var str = String(text || "");
    if (maxWidth <= 12) { return ""; }
    if (ctx.measureText(str).width <= maxWidth) { return str; }
    var ellipsis = "...";
    var ellipsisW = ctx.measureText(ellipsis).width;
    var trimmed = str;
    while (trimmed.length > 1 && ctx.measureText(trimmed).width + ellipsisW > maxWidth) {
      trimmed = trimmed.slice(0, -1);
    }
    return trimmed + ellipsis;
  }

  function animateReveal(canvas, drawFrame, skipAnimation) {
    if (canvas._animRaf) {
      window.cancelAnimationFrame(canvas._animRaf);
      canvas._animRaf = null;
    }
    if (skipAnimation || prefersReducedMotion() || typeof window.requestAnimationFrame !== "function") {
      drawFrame(1);
      return;
    }
    var start = null;
    var duration = 260;
    function step(ts) {
      if (start === null) { start = ts; }
      var raw = Math.min(1, (ts - start) / duration);
      var eased = 1 - Math.pow(1 - raw, 3);
      drawFrame(eased);
      if (raw < 1) {
        canvas._animRaf = window.requestAnimationFrame(step);
      } else {
        canvas._animRaf = null;
      }
    }
    canvas._animRaf = window.requestAnimationFrame(step);
  }

  function ensureTooltip() {
    if (!tooltipEl) {
      tooltipEl = document.createElement("div");
      tooltipEl.className = "chart-tooltip";
      tooltipEl.hidden = true;
      document.body.appendChild(tooltipEl);
    }
    return tooltipEl;
  }

  function showTooltip(event, text) {
    var tip = ensureTooltip();
    tip.textContent = String(text || "");
    tip.hidden = false;
    var tw = tip.offsetWidth || 160;
    var th = tip.offsetHeight || 28;
    var minX = window.scrollX + 8;
    var maxX = Math.max(minX, window.scrollX + window.innerWidth - tw - 8);
    var left = Math.max(minX, Math.min(event.pageX + 12, maxX));
    var top = event.pageY - th - 10;
    if (top < window.scrollY + 8) {
      top = event.pageY + 14;
    }
    tip.style.left = Math.round(left) + "px";
    tip.style.top = Math.round(top) + "px";
  }

  function hideTooltip() {
    if (tooltipEl) { tooltipEl.hidden = true; }
  }

  function attachHitRegions(canvas, regions) {
    canvas._hitRegions = regions || [];
    if (canvas._tooltipBound) { return; }
    canvas._tooltipBound = true;
    canvas.addEventListener("mousemove", function (event) {
      var rect = canvas.getBoundingClientRect();
      var mx = event.clientX - rect.left;
      var my = event.clientY - rect.top;
      var hit = null;
      var list = canvas._hitRegions || [];
      for (var i = 0; i < list.length; i++) {
        if (list[i].contains(mx, my)) {
          hit = list[i];
          break;
        }
      }
      if (hit) {
        canvas.style.cursor = "pointer";
        showTooltip(event, hit.text);
      } else {
        canvas.style.cursor = "default";
        hideTooltip();
      }
    });
    canvas.addEventListener("mouseleave", hideTooltip);
  }

  function measureBoxWidth(canvas) {
    var parentW = canvas.parentElement ? canvas.parentElement.clientWidth : 0;
    var rect = canvas.getBoundingClientRect();
    return Math.max(200, Math.floor(parentW || rect.width || 320));
  }

  function setupCanvas(canvas, desiredHeight) {
    var dpr = window.devicePixelRatio || 1;
    var width = measureBoxWidth(canvas);
    var height = Math.round(desiredHeight || Number(canvas.getAttribute("height")) || 255);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = "100%";
    canvas.style.height = height + "px";
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    return { ctx: ctx, width: width, height: height };
  }

  function registerResponsiveRedraw(canvas, redrawFn) {
    canvas._bhesajRedraw = redrawFn;
    var container = canvas.parentElement || canvas;
    if (!container) { return; }
    container._bhesajCanvas = canvas;
    container._bhesajLastW = measureBoxWidth(canvas);

    if (typeof window.ResizeObserver === "function") {
      if (!containerObserver) {
        containerObserver = new window.ResizeObserver(function (entries) {
          entries.forEach(function (entry) {
            var target = entry.target;
            var cv = target._bhesajCanvas;
            if (!cv || !document.body.contains(cv) || typeof cv._bhesajRedraw !== "function") {
              return;
            }
            var newW = Math.floor(entry.contentRect ? entry.contentRect.width : target.clientWidth);
            if (!newW || Math.abs(newW - (target._bhesajLastW || 0)) < 2) {
              return;
            }
            target._bhesajLastW = newW;
            if (target._bhesajRaf) { window.cancelAnimationFrame(target._bhesajRaf); }
            target._bhesajRaf = window.requestAnimationFrame(function () {
              target._bhesajRaf = null;
              try { cv._bhesajRedraw(true); } catch (e) { /* ignore detached canvas */ }
            });
          });
        });
      }
      if (observedContainers.indexOf(container) === -1) {
        observedContainers.push(container);
        containerObserver.observe(container);
      }
    }
  }

  function drawEmptyState(canvas, message) {
    registerResponsiveRedraw(canvas, function () { drawEmptyState(canvas, message); });
    var palette = getThemePalette();
    var box = setupCanvas(canvas, Number(canvas.getAttribute("height")) || 235);
    attachHitRegions(canvas, []);
    box.ctx.fillStyle = palette.muted;
    box.ctx.font = "13px 'Inter', 'Segoe UI', system-ui, sans-serif";
    box.ctx.textAlign = "center";
    box.ctx.fillText(fitText(box.ctx, message, box.width - 24), box.width / 2, box.height / 2);
  }

  function renderDoughnut(canvas, items, centerCaption, skipAnimation) {
    registerResponsiveRedraw(canvas, function (skip) {
      renderDoughnut(canvas, items, centerCaption, skip);
    });
    var total = items.reduce(function (acc, item) { return acc + item.value; }, 0);
    if (total <= 0) {
      drawEmptyState(canvas, "No inventory records available in this scope.");
      return;
    }

    var baseWidth = measureBoxWidth(canvas);
    var stacked = baseWidth < 430;
    var targetH = stacked ? 295 : 255;

    animateReveal(canvas, function (progress) {
      var palette = getThemePalette();
      var box = setupCanvas(canvas, targetH);
      var ctx = box.ctx;

      var outerR = stacked
        ? Math.min(76, box.width * 0.27)
        : Math.min(88, box.width * 0.19, box.height * 0.37);
      var innerR = outerR * 0.58;
      var cx = stacked
        ? Math.round(box.width / 2)
        : Math.max(outerR + 18, Math.round(box.width * 0.25));
      var cy = stacked ? 98 : Math.round(box.height / 2);

      var start = -Math.PI / 2;
      var regions = [];
      items.forEach(function (item) {
        if (item.value <= 0) { return; }
        var fullAngle = (item.value / total) * Math.PI * 2;
        var angle = fullAngle * progress;
        var end = start + angle;
        ctx.beginPath();
        ctx.arc(cx, cy, outerR, start, end);
        ctx.arc(cx, cy, innerR, end, start, true);
        ctx.closePath();
        ctx.fillStyle = item.color;
        ctx.fill();

        if (progress >= 1) {
          (function (sA, eA, it) {
            var pct = Math.round((it.value / total) * 100);
            regions.push({
              text: it.label + ": " + it.value + " (" + pct + "%)",
              contains: function (mx, my) {
                var dx = mx - cx, dy = my - cy;
                var r = Math.sqrt(dx * dx + dy * dy);
                if (r < innerR || r > outerR) { return false; }
                var ang = Math.atan2(dy, dx);
                if (ang < -Math.PI / 2) { ang += Math.PI * 2; }
                return ang >= sA && ang <= eA;
              }
            });
          })(start, start + fullAngle, item);
        }

        start += angle;
      });
      if (progress >= 1) {
        attachHitRegions(canvas, regions);
      }

      ctx.fillStyle = palette.strong;
      ctx.font = "700 22px 'Inter', 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(total), cx, cy + 4);
      ctx.fillStyle = palette.muted;
      ctx.font = "11px 'Inter', 'Segoe UI', system-ui, sans-serif";
      ctx.fillText(centerCaption || "Tracked slots", cx, cy + 20);

      if (stacked) {
        var colCount = 2;
        var colW = (box.width - 24) / colCount;
        var yStart = 198;
        items.forEach(function (item, idx) {
          var col = idx % colCount;
          var row = Math.floor(idx / colCount);
          var lx = 12 + col * colW;
          var ly = yStart + row * 44;
          var pct = Math.round((item.value / total) * 100);

          ctx.fillStyle = item.color;
          ctx.beginPath();
          ctx.roundRect(lx, ly + 1, 11, 11, 3);
          ctx.fill();

          ctx.textAlign = "left";
          ctx.fillStyle = palette.text;
          ctx.font = "600 12px 'Inter', 'Segoe UI', system-ui, sans-serif";
          ctx.fillText(fitText(ctx, item.label, colW - 22), lx + 17, ly + 11);

          ctx.fillStyle = palette.muted;
          ctx.font = "11.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
          ctx.fillText(item.value + " (" + pct + "%)", lx + 17, ly + 27);
        });
      } else {
        var legX = cx + outerR + 24;
        var valRightX = box.width - 12;
        var legRowH = 30;
        var lyStart = Math.max(24, Math.round(cy - (items.length * legRowH) / 2 + 6));
        items.forEach(function (item, idx) {
          var y = lyStart + idx * legRowH;
          var pct = Math.round((item.value / total) * 100);
          var valText = item.value + " (" + pct + "%)";

          ctx.fillStyle = item.color;
          ctx.beginPath();
          ctx.roundRect(legX, y, 12, 12, 3);
          ctx.fill();

          ctx.font = "12px 'Inter', 'Segoe UI', system-ui, sans-serif";
          var valW = ctx.measureText(valText).width;
          ctx.fillStyle = palette.muted;
          ctx.textAlign = "right";
          ctx.fillText(valText, valRightX, y + 10);

          ctx.fillStyle = palette.text;
          ctx.font = "600 12.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
          ctx.textAlign = "left";
          var labelMaxW = valRightX - valW - legX - 28;
          ctx.fillText(fitText(ctx, item.label, labelMaxW), legX + 18, y + 10);
        });
      }
    }, skipAnimation);
  }

  function renderConsumptionLine(canvas, series, skipAnimation) {
    registerResponsiveRedraw(canvas, function (skip) {
      renderConsumptionLine(canvas, series, skip);
    });
    if (!series || !series.labels || !series.labels.length) {
      drawEmptyState(canvas, "No consumption history available for this selection.");
      return;
    }
    var hasAnyPoint = series.historical.some(function (v) { return v !== null && v !== undefined; }) ||
                      (series.forecast_daily && series.forecast_daily > 0);
    if (!hasAnyPoint) {
      drawEmptyState(canvas, "No recorded consumption for " + (series.medicine_name || "this medicine") + ".");
      return;
    }

    var baseWidth = measureBoxWidth(canvas);
    var stackedLegend = baseWidth < 400;
    var attrH = Number(canvas.getAttribute("height")) || 260;
    var targetH = baseWidth < 480 ? 255 : Math.max(attrH, 260);

    animateReveal(canvas, function (progress) {
      var palette = getThemePalette();
      var box = setupCanvas(canvas, targetH);
      var ctx = box.ctx;
      var pad = { top: stackedLegend ? 46 : 32, right: 18, bottom: 38, left: 46 };
      var plotW = Math.max(120, box.width - pad.left - pad.right);
      var plotH = Math.max(100, box.height - pad.top - pad.bottom);

      var allVals = series.historical.concat(series.forecast).filter(function (v) {
        return v !== null && v !== undefined;
      });
      if (series.safety_stock !== null && series.safety_stock !== undefined) {
        allVals.push(series.safety_stock);
      }
      var maxVal = Math.max.apply(null, allVals.concat([5]));
      maxVal = Math.ceil(maxVal * 1.15);

      ctx.strokeStyle = palette.grid;
      ctx.lineWidth = 1;
      ctx.fillStyle = palette.muted;
      ctx.font = "11px 'Inter', 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign = "right";
      for (var g = 0; g <= 4; g++) {
        var val = Math.round((maxVal * g) / 4);
        var gy = pad.top + plotH - (g / 4) * plotH;
        ctx.beginPath();
        ctx.moveTo(pad.left, gy);
        ctx.lineTo(pad.left + plotW, gy);
        ctx.stroke();
        ctx.fillText(String(val), pad.left - 8, gy + 4);
      }

      var n = series.labels.length;
      function xAt(i) { return pad.left + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2); }
      function yAt(v) { return pad.top + plotH - (v / maxVal) * plotH; }

      ctx.textAlign = "center";
      ctx.fillStyle = palette.muted;
      ctx.font = "11px 'Inter', 'Segoe UI', system-ui, sans-serif";
      var maxTicks = Math.max(3, Math.floor(plotW / 72));
      var step = Math.max(1, Math.ceil(n / maxTicks));
      for (var i = 0; i < n; i += step) {
        ctx.fillText(series.labels[i], xAt(i), pad.top + plotH + 19);
      }

      if (series.safety_stock !== null && series.safety_stock !== undefined) {
        var sy = yAt(series.safety_stock);
        ctx.save();
        ctx.strokeStyle = palette.red;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(pad.left, sy);
        ctx.lineTo(pad.left + plotW, sy);
        ctx.stroke();
        ctx.restore();

        var ssText = "Safety stock: " + series.safety_stock;
        ctx.font = "600 10.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
        var ssW = ctx.measureText(ssText).width + 10;
        var ssY = Math.max(pad.top + 13, sy - 5);
        ctx.fillStyle = palette.surface;
        ctx.fillRect(pad.left + plotW - ssW, ssY - 11, ssW, 14);
        ctx.fillStyle = palette.red;
        ctx.textAlign = "right";
        ctx.fillText(ssText, pad.left + plotW - 4, ssY);
      }

      var regions = [];
      ctx.save();
      ctx.beginPath();
      ctx.rect(pad.left - 6, pad.top - 6, (plotW + 12) * progress, plotH + 12);
      ctx.clip();

      // Subtle translucent teal gradient fill under observed historical points
      var firstHistIdx = -1;
      var lastHistIdx = -1;
      var histPoints = [];
      series.historical.forEach(function (v, idx) {
        if (v !== null && v !== undefined) {
          if (firstHistIdx === -1) { firstHistIdx = idx; }
          lastHistIdx = idx;
          histPoints.push({ x: xAt(idx), y: yAt(v) });
        }
      });
      if (histPoints.length >= 2) {
        var areaGrad = ctx.createLinearGradient(0, pad.top, 0, pad.top + plotH);
        areaGrad.addColorStop(0, "rgba(13, 148, 136, 0.16)");
        areaGrad.addColorStop(1, "rgba(13, 148, 136, 0.0)");
        ctx.beginPath();
        ctx.moveTo(histPoints[0].x, pad.top + plotH);
        histPoints.forEach(function (pt) { ctx.lineTo(pt.x, pt.y); });
        ctx.lineTo(histPoints[histPoints.length - 1].x, pad.top + plotH);
        ctx.closePath();
        ctx.fillStyle = areaGrad;
        ctx.fill();
      }

      ctx.strokeStyle = palette.teal;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      var started = false;
      series.historical.forEach(function (v, idx) {
        if (v === null || v === undefined) { started = false; return; }
        var px = xAt(idx), py = yAt(v);
        if (!started) { ctx.moveTo(px, py); started = true; }
        else { ctx.lineTo(px, py); }
      });
      ctx.stroke();

      series.historical.forEach(function (v, idx) {
        if (v === null || v === undefined) { return; }
        var px = xAt(idx), py = yAt(v);
        ctx.fillStyle = palette.teal;
        ctx.beginPath();
        ctx.arc(px, py, 3.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = palette.surface;
        ctx.lineWidth = 1.2;
        ctx.stroke();
        regions.push({
          text: series.labels[idx] + " — Observed: " + v + " " + (series.unit || "units"),
          contains: function (mx, my) {
            return Math.abs(mx - px) <= 8 && Math.abs(my - py) <= 8;
          }
        });
      });

      ctx.save();
      ctx.strokeStyle = palette.amber;
      ctx.lineWidth = 2.5;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      started = false;
      series.forecast.forEach(function (v, idx) {
        if (v === null || v === undefined) { started = false; return; }
        var px = xAt(idx), py = yAt(v);
        if (!started) { ctx.moveTo(px, py); started = true; }
        else { ctx.lineTo(px, py); }
      });
      ctx.stroke();
      ctx.restore();

      series.forecast.forEach(function (v, idx) {
        if (v === null || v === undefined) { return; }
        var px = xAt(idx), py = yAt(v);
        ctx.fillStyle = palette.amber;
        ctx.beginPath();
        ctx.arc(px, py, 3.2, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = palette.surface;
        ctx.lineWidth = 1.2;
        ctx.stroke();
        regions.push({
          text: series.labels[idx] + " — Forecast: " + v + " " + (series.unit || "units") + "/day",
          contains: function (mx, my) {
            return Math.abs(mx - px) <= 8 && Math.abs(my - py) <= 8;
          }
        });
      });

      ctx.restore();
      if (progress >= 1) {
        attachHitRegions(canvas, regions);
      }

      // Adaptive Legend
      ctx.textAlign = "left";
      ctx.font = "600 11.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
      var leg1Text = "Historical daily";
      var leg2Text = "Forecast (" + series.forecast_daily + "/day)";
      ctx.fillStyle = palette.teal;
      ctx.fillRect(pad.left, 9, 14, 3.5);
      ctx.fillStyle = palette.text;
      ctx.fillText(leg1Text, pad.left + 20, 14);
      var leg1W = ctx.measureText(leg1Text).width;

      if (stackedLegend) {
        ctx.fillStyle = palette.amber;
        ctx.fillRect(pad.left, 26, 14, 3.5);
        ctx.fillStyle = palette.text;
        ctx.fillText(leg2Text, pad.left + 20, 31);
      } else {
        var leg2X = pad.left + 20 + leg1W + 18;
        ctx.fillStyle = palette.amber;
        ctx.fillRect(leg2X, 9, 14, 3.5);
        ctx.fillStyle = palette.text;
        ctx.fillText(fitText(ctx, leg2Text, box.width - leg2X - 24), leg2X + 20, 14);
      }
    }, skipAnimation);
  }

  function renderHorizontalBars(canvas, bars, skipAnimation) {
    registerResponsiveRedraw(canvas, function (skip) {
      renderHorizontalBars(canvas, bars, skip);
    });
    if (!bars || !bars.length) {
      drawEmptyState(canvas, "No stockout risks projected within the 60-day horizon.");
      return;
    }

    var baseWidth = measureBoxWidth(canvas);
    var stacked = baseWidth < 460;
    var rowH = stacked ? 44 : 31;
    var targetH = stacked
      ? Math.max(220, bars.length * rowH + 14)
      : Math.max(Number(canvas.getAttribute("height")) || 245, bars.length * rowH + 16);

    animateReveal(canvas, function (progress) {
      var palette = getThemePalette();
      var box = setupCanvas(canvas, targetH);
      var ctx = box.ctx;
      var maxDays = Math.max.apply(null, bars.map(function (b) { return b.days_remaining; }).concat([7]));

      var colors = {
        CRITICAL: palette.red,
        HIGH: palette.orange,
        MEDIUM: palette.amber,
        LOW: palette.blue,
        SAFE: palette.tealDark
      };
      var regions = [];

      if (stacked) {
        var padX = 8;
        var barWMax = Math.max(100, box.width - padX * 2);
        bars.forEach(function (b, i) {
          var y = 8 + i * rowH;
          var facTag = b.label.indexOf("(FAC-") !== -1 ? " (" + b.label.split("(FAC-")[1] : "";
          var fullShort = b.medicine_name + facTag;

          ctx.font = "600 12px 'Inter', 'Segoe UI', system-ui, sans-serif";
          var daysStr = b.days_remaining + "d";
          var daysW = ctx.measureText(daysStr).width;

          ctx.fillStyle = palette.text;
          ctx.textAlign = "left";
          ctx.fillText(fitText(ctx, fullShort, barWMax - daysW - 12), padX, y + 14);

          ctx.fillStyle = palette.strong;
          ctx.textAlign = "right";
          ctx.fillText(daysStr, box.width - padX, y + 14);

          var targetW = Math.max(8, Math.round((b.days_remaining / maxDays) * barWMax));
          var w = Math.max(4, Math.round(targetW * progress));
          ctx.fillStyle = palette.track;
          ctx.beginPath();
          ctx.roundRect(padX, y + 22, barWMax, 11, 4);
          ctx.fill();

          ctx.fillStyle = colors[b.risk_level] || palette.teal;
          ctx.beginPath();
          ctx.roundRect(padX, y + 22, w, 11, 4);
          ctx.fill();

          regions.push({
            text: b.medicine_name + " @ " + b.facility_name + ": " + b.days_remaining + "d (" + b.risk_level + ")",
            contains: function (mx, my) {
              return mx >= 0 && mx <= box.width && my >= y && my <= y + rowH;
            }
          });
        });
      } else {
        var labelW = Math.min(230, Math.round(box.width * 0.44));
        var padRight = 46;
        var barAreaW = Math.max(80, box.width - labelW - padRight);
        bars.forEach(function (b, i) {
          var y = 8 + i * rowH;
          var facTag = b.label.indexOf("(FAC-") !== -1 ? " (" + b.label.split("(FAC-")[1] : "";
          var labelText = b.medicine_name + facTag;

          ctx.fillStyle = palette.text;
          ctx.font = "12px 'Inter', 'Segoe UI', system-ui, sans-serif";
          ctx.textAlign = "right";
          ctx.fillText(fitText(ctx, labelText, labelW - 14), labelW - 10, y + 16);

          var targetW = Math.max(8, Math.round((b.days_remaining / maxDays) * barAreaW));
          var w = Math.max(4, Math.round(targetW * progress));
          ctx.fillStyle = palette.track;
          ctx.beginPath();
          ctx.roundRect(labelW, y + 4, barAreaW, 16, 4);
          ctx.fill();

          ctx.fillStyle = colors[b.risk_level] || palette.teal;
          ctx.beginPath();
          ctx.roundRect(labelW, y + 4, w, 16, 4);
          ctx.fill();

          ctx.fillStyle = palette.strong;
          ctx.font = "600 11.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
          ctx.textAlign = "left";
          ctx.fillText(b.days_remaining + "d", labelW + barAreaW + 8, y + 16);

          regions.push({
            text: b.medicine_name + " @ " + b.facility_name + ": " + b.days_remaining + "d (" + b.risk_level + ")",
            contains: function (mx, my) {
              return mx >= 0 && mx <= box.width && my >= y && my <= y + rowH;
            }
          });
        });
      }

      if (progress >= 1) {
        attachHitRegions(canvas, regions);
      }
    }, skipAnimation);
  }

  function renderVerticalBars(canvas, items, emptyMessage, skipAnimation) {
    registerResponsiveRedraw(canvas, function (skip) {
      renderVerticalBars(canvas, items, emptyMessage, skip);
    });
    var total = items.reduce(function (s, i) { return s + i.value; }, 0);
    if (!items.length || total <= 0) {
      drawEmptyState(canvas, emptyMessage || "No active batches in this scope.");
      return;
    }

    var baseWidth = measureBoxWidth(canvas);
    var attrH = Number(canvas.getAttribute("height")) || 255;
    var targetH = baseWidth < 480 ? 245 : Math.max(attrH, 255);

    animateReveal(canvas, function (progress) {
      var palette = getThemePalette();
      var box = setupCanvas(canvas, targetH);
      var ctx = box.ctx;
      var pad = { top: 26, right: 12, bottom: 38, left: 44 };
      var plotW = Math.max(100, box.width - pad.left - pad.right);
      var plotH = Math.max(90, box.height - pad.top - pad.bottom);
      var maxVal = Math.max.apply(null, items.map(function (i) { return i.value; }).concat([4]));

      // Y-axis gridlines & numeric ticks
      ctx.strokeStyle = palette.grid;
      ctx.lineWidth = 1;
      ctx.fillStyle = palette.muted;
      ctx.font = "11px 'Inter', 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign = "right";
      for (var g = 0; g <= 4; g++) {
        var tickVal = Math.round((maxVal * g) / 4);
        var gy = pad.top + plotH - (g / 4) * plotH;
        ctx.beginPath();
        ctx.moveTo(pad.left, gy);
        ctx.lineTo(pad.left + plotW, gy);
        ctx.stroke();
        ctx.fillText(String(tickVal), pad.left - 8, gy + 4);
      }

      var slotW = plotW / items.length;
      var barW = Math.min(46, Math.max(14, slotW * 0.6));
      var labelFont = slotW < 52 ? "10px 'Inter', 'Segoe UI', system-ui, sans-serif"
                                  : "11px 'Inter', 'Segoe UI', system-ui, sans-serif";

      var regions = [];
      items.forEach(function (item, idx) {
        var x = pad.left + idx * slotW + (slotW - barW) / 2;
        var fullH = item.value > 0 ? Math.max(6, Math.round((item.value / maxVal) * plotH)) : 0;
        var h = Math.round(fullH * progress);
        var y = pad.top + plotH - h;

        ctx.fillStyle = item.color || palette.teal;
        if (h > 0) {
          ctx.beginPath();
          ctx.roundRect(x, y, barW, h, [4, 4, 0, 0]);
          ctx.fill();
        }

        ctx.fillStyle = palette.strong;
        ctx.font = "600 11.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(String(item.value), x + barW / 2, Math.max(14, y - 5));

        ctx.fillStyle = palette.muted;
        ctx.font = labelFont;
        ctx.fillText(fitText(ctx, item.label, slotW - 4), x + barW / 2, pad.top + plotH + 17);

        regions.push({
          text: (item.fullLabel || item.label) + ": " + item.value,
          contains: function (mx, my) {
            return mx >= pad.left + idx * slotW && mx <= pad.left + (idx + 1) * slotW && my >= pad.top && my <= pad.top + plotH;
          }
        });
      });
      if (progress >= 1) {
        attachHitRegions(canvas, regions);
      }
    }, skipAnimation);
  }

  function renderGroupedFacilityBars(canvas, rows, skipAnimation) {
    registerResponsiveRedraw(canvas, function (skip) {
      renderGroupedFacilityBars(canvas, rows, skip);
    });
    if (!rows || !rows.length) {
      drawEmptyState(canvas, "No facility comparison data available.");
      return;
    }

    var baseWidth = measureBoxWidth(canvas);
    var rotateLabels = baseWidth < 520;
    var attrH = Number(canvas.getAttribute("height")) || 260;
    var targetH = rotateLabels ? 275 : Math.max(attrH, 265);

    animateReveal(canvas, function (progress) {
      var palette = getThemePalette();
      var box = setupCanvas(canvas, targetH);
      var ctx = box.ctx;
      var pad = { top: 30, right: 14, bottom: rotateLabels ? 50 : 38, left: 40 };
      var plotW = Math.max(120, box.width - pad.left - pad.right);
      var plotH = Math.max(90, box.height - pad.top - pad.bottom);

      var maxVal = 4;
      rows.forEach(function (r) {
        maxVal = Math.max(maxVal, r.healthy || 0, r.critical || 0, r.low || 0);
      });

      ctx.strokeStyle = palette.grid;
      ctx.lineWidth = 1;
      ctx.fillStyle = palette.muted;
      ctx.font = "11px 'Inter', 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign = "right";
      for (var g = 0; g <= 4; g++) {
        var tickVal = Math.round((maxVal * g) / 4);
        var gy = pad.top + plotH - (g / 4) * plotH;
        ctx.beginPath();
        ctx.moveTo(pad.left, gy);
        ctx.lineTo(pad.left + plotW, gy);
        ctx.stroke();
        ctx.fillText(String(tickVal), pad.left - 8, gy + 4);
      }

      var slotW = plotW / rows.length;
      var barW = Math.min(20, Math.max(6, (slotW * 0.68) / 2));
      var regions = [];

      rows.forEach(function (r, idx) {
        var groupX = pad.left + idx * slotW + (slotW - barW * 2 - 4) / 2;
        var hHealthy = r.healthy > 0 ? Math.max(5, Math.round((r.healthy / maxVal) * plotH * progress)) : 0;
        var hCrit = r.critical > 0 ? Math.max(5, Math.round((r.critical / maxVal) * plotH * progress)) : 0;

        ctx.fillStyle = palette.tealDark;
        if (hHealthy > 0) {
          ctx.beginPath();
          ctx.roundRect(groupX, pad.top + plotH - hHealthy, barW, hHealthy, [3, 3, 0, 0]);
          ctx.fill();
        }
        ctx.fillStyle = palette.red;
        if (hCrit > 0) {
          ctx.beginPath();
          ctx.roundRect(groupX + barW + 4, pad.top + plotH - hCrit, barW, hCrit, [3, 3, 0, 0]);
          ctx.fill();
        }

        var centerX = pad.left + idx * slotW + slotW / 2;
        var shortCode = r.label.replace("FAC-", "");
        ctx.fillStyle = palette.muted;
        ctx.font = "11px 'Inter', 'Segoe UI', system-ui, sans-serif";
        if (rotateLabels || slotW < 38) {
          ctx.save();
          ctx.translate(centerX + 2, pad.top + plotH + 10);
          ctx.rotate(-Math.PI / 5);
          ctx.textAlign = "right";
          ctx.fillText(shortCode, 0, 4);
          ctx.restore();
        } else {
          ctx.textAlign = "center";
          ctx.fillText(shortCode, centerX, pad.top + plotH + 17);
        }

        regions.push({
          text: r.name + " — Healthy: " + r.healthy + ", Critical alerts: " + r.critical + ", Low stock: " + r.low,
          contains: function (mx, my) {
            return mx >= pad.left + idx * slotW && mx <= pad.left + (idx + 1) * slotW && my >= pad.top && my <= pad.top + plotH;
          }
        });
      });
      if (progress >= 1) {
        attachHitRegions(canvas, regions);
      }

      ctx.textAlign = "left";
      ctx.font = "600 11.5px 'Inter', 'Segoe UI', system-ui, sans-serif";
      var gLeg1 = "Healthy medicines";
      ctx.fillStyle = palette.tealDark;
      ctx.fillRect(pad.left, 8, 10, 10);
      ctx.fillStyle = palette.text;
      ctx.fillText(gLeg1, pad.left + 15, 17);
      var gLeg1W = ctx.measureText(gLeg1).width;
      var gLeg2X = pad.left + 15 + gLeg1W + 18;
      ctx.fillStyle = palette.red;
      ctx.fillRect(gLeg2X, 8, 10, 10);
      ctx.fillStyle = palette.text;
      ctx.fillText(fitText(ctx, "Critical stockouts", box.width - gLeg2X - 20), gLeg2X + 15, 17);
    }, skipAnimation);
  }

  function drawDashboard(payload, skipAnimation) {
    if (!payload) { return; }
    var palette = getThemePalette();

    var healthEl = document.getElementById("chart-health");
    if (healthEl && payload.inventory_health) {
      var h = payload.inventory_health;
      renderDoughnut(healthEl, [
        { label: "Healthy stock", value: h.healthy, color: palette.tealDark },
        { label: "Low stock", value: h.low, color: palette.amber },
        { label: "Critical stock", value: h.critical, color: palette.red },
        { label: "Out of stock", value: h.no_stock, color: palette.neutral }
      ], "Tracked slots", skipAnimation);
    }

    var consEl = document.getElementById("chart-consumption");
    if (consEl) {
      renderConsumptionLine(consEl, payload.consumption_series, skipAnimation);
    }

    var stockoutEl = document.getElementById("chart-stockout");
    if (stockoutEl) {
      renderHorizontalBars(stockoutEl, payload.stockout_bars || [], skipAnimation);
    }

    var expiryEl = document.getElementById("chart-expiry");
    if (expiryEl && payload.expiry_buckets) {
      var e = payload.expiry_buckets;
      renderVerticalBars(expiryEl, [
        { label: "Expired", fullLabel: "Expired batches", value: e.expired, color: palette.redDark },
        { label: "<=7d", fullLabel: "Expiring within 7 days", value: e.within_7, color: palette.red },
        { label: "8-15d", fullLabel: "Expiring in 8-15 days", value: e.within_15, color: palette.orange },
        { label: "16-30d", fullLabel: "Expiring in 16-30 days", value: e.within_30, color: palette.amber },
        { label: "31-60d", fullLabel: "Expiring in 31-60 days", value: e.within_60, color: palette.blue },
        { label: ">60d", fullLabel: "Safe (>60 days)", value: e.safe, color: palette.tealDark }
      ], null, skipAnimation);
    }

    var facCompEl = document.getElementById("chart-facility-comparison");
    if (facCompEl) {
      renderGroupedFacilityBars(facCompEl, payload.facility_comparison_bars || [], skipAnimation);
    }
  }

  function initAllCharts() {
    if (containerObserver) {
      containerObserver.disconnect();
      observedContainers = [];
    }

    var dataEl = document.getElementById("dashboard-charts-data");
    if (dataEl) {
      try {
        var initial = JSON.parse(dataEl.textContent);
        drawDashboard(initial, false);

        var medSelect = document.getElementById("chart-medicine-select");
        if (medSelect && medSelect.dataset.bound !== "1") {
          medSelect.dataset.bound = "1";
          medSelect.addEventListener("change", function () {
            var statusEl = document.getElementById("chart-consumption-status");
            var medId = medSelect.value;
            var facId = medSelect.dataset.facilityId || "";
            var days = medSelect.dataset.daysRange || "21";
            var url = "/api/dashboard/medicine-series/" + encodeURIComponent(medId) +
                      "?days=" + encodeURIComponent(days) +
                      (facId ? "&facility_id=" + encodeURIComponent(facId) : "");

            if (medAbortController) { medAbortController.abort(); }
            medAbortController = new AbortController();

            if (statusEl) { statusEl.textContent = "Loading..."; }
            fetch(url, { credentials: "same-origin", signal: medAbortController.signal })
              .then(function (r) {
                if (r.redirected) {
                  window.location.assign(r.url);
                  return null;
                }
                var ct = (r.headers.get("content-type") || "").toLowerCase();
                if (!r.ok || ct.indexOf("application/json") === -1) {
                  throw new Error("HTTP " + r.status);
                }
                return r.json();
              })
              .then(function (series) {
                if (!series) { return; }
                var liveDataEl = document.getElementById("dashboard-charts-data");
                if (liveDataEl) {
                  var currentData;
                  try {
                    currentData = JSON.parse(liveDataEl.textContent);
                  } catch (e) {
                    currentData = Object.assign({}, initial);
                  }
                  if (!currentData || typeof currentData !== "object") {
                    currentData = {};
                  }
                  currentData.consumption_series = series;
                  liveDataEl.textContent = JSON.stringify(currentData);
                }
                var consEl = document.getElementById("chart-consumption");
                if (consEl) { renderConsumptionLine(consEl, series, false); }
                if (statusEl) { statusEl.textContent = ""; }
              })
              .catch(function (err) {
                if (err && err.name === "AbortError") { return; }
                if (statusEl) { statusEl.textContent = "Unable to load consumption series."; }
              });
          });
        }
      } catch (err) {
        console.error("Failed to initialize dashboard charts:", err);
      }
    }

    var fcDataEl = document.getElementById("forecast-chart-data");
    var fcCanvas = document.getElementById("chart-forecast-workspace");
    if (fcDataEl && fcCanvas) {
      try {
        var fcSeries = JSON.parse(fcDataEl.textContent);
        renderConsumptionLine(fcCanvas, fcSeries, false);
      } catch (err) {
        drawEmptyState(fcCanvas, "Forecast chart data unavailable.");
      }
    }

    var soDataEl = document.getElementById("stockout-chart-data");
    var soCanvas = document.getElementById("chart-stockout-page");
    if (soDataEl && soCanvas) {
      try {
        var soBars = JSON.parse(soDataEl.textContent);
        renderHorizontalBars(soCanvas, soBars, false);
      } catch (err) {
        drawEmptyState(soCanvas, "Stockout chart data unavailable.");
      }
    }

    var expDataEl = document.getElementById("expiry-charts-data");
    if (expDataEl) {
      try {
        var expData = JSON.parse(expDataEl.textContent);
        var palette = getThemePalette();
        var distEl = document.getElementById("chart-expiry-dist");
        if (distEl && expData.distribution) {
          var d = expData.distribution;
          renderVerticalBars(distEl, [
            { label: "Expired", fullLabel: "Expired", value: d.expired, color: palette.redDark },
            { label: "<=7d", fullLabel: "Within 7 days", value: d.within_7, color: palette.red },
            { label: "8-15d", fullLabel: "8-15 days", value: d.within_15, color: palette.orange },
            { label: "16-30d", fullLabel: "16-30 days", value: d.within_30, color: palette.amber },
            { label: "31-60d", fullLabel: "31-60 days", value: d.within_60, color: palette.blue },
            { label: ">60d", fullLabel: ">60 days", value: d.safe, color: palette.tealDark }
          ], null, false);
        }
        var facEl = document.getElementById("chart-expiry-facility");
        if (facEl) {
          renderVerticalBars(
            facEl,
            (expData.by_facility || []).map(function (f) {
              return { label: f.label, fullLabel: f.name + " (est. wastage units)", value: f.wastage, color: palette.amber };
            }),
            "No facility wastage exposure projected.",
            false
          );
        }
        var medEl = document.getElementById("chart-expiry-wastage");
        if (medEl) {
          renderVerticalBars(
            medEl,
            (expData.by_medicine || []).map(function (m) {
              return { label: m.label, fullLabel: m.name + " (est. wastage units)", value: m.wastage, color: palette.red };
            }),
            "No medicine wastage projected.",
            false
          );
        }
      } catch (err) {
        console.error("Failed to initialize expiry charts:", err);
      }
    }
  }

  // Fallback for browsers without ResizeObserver
  window.addEventListener("resize", function () {
    if (typeof window.ResizeObserver === "function") { return; }
    if (resizeTimer) { window.clearTimeout(resizeTimer); }
    resizeTimer = window.setTimeout(function () {
      document.querySelectorAll("canvas").forEach(function (cv) {
        if (typeof cv._bhesajRedraw === "function") {
          try { cv._bhesajRedraw(true); } catch (e) { /* ignore detached canvas */ }
        }
      });
    }, 100);
  });

  window.BhesajCharts = {
    drawDashboard: drawDashboard,
    renderConsumptionLine: renderConsumptionLine,
    initAllCharts: initAllCharts
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAllCharts);
  } else {
    initAllCharts();
  }
})();
