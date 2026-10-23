// Device page: the strip-chart recorder and live updates.
//
// - The chart shows one metric over 1 h, 24 h or 7 d. Data comes from the
//   page's chart-data endpoint (already averaged into at most 500 points).
// - Every 5 seconds the page polls GET /api/v1/devices/{id}/readings/latest/
//   (with the browser session). New values update the latest-readings
//   table and the status LED, and a new value of the charted metric is added
//   at the right edge of the chart while the window scrolls left.
// - Time is a linear axis of epoch milliseconds; tick labels are formatted
//   here in UTC, so Chart.js needs no date adapter.
(function () {
  "use strict";

  const page = document.querySelector("[data-device-page]");
  if (!page || typeof window.Chart === "undefined") {
    return;
  }

  const POLL_INTERVAL_MS = 5000;
  const RANGE_MS = { "1h": 3600e3, "24h": 24 * 3600e3, "7d": 7 * 24 * 3600e3 };
  const TICK_STEP_MS = { "1h": 10 * 60e3, "24h": 3 * 3600e3, "7d": 24 * 3600e3 };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const css = getComputedStyle(document.documentElement);
  const token = function (name) {
    return css.getPropertyValue(name).trim();
  };
  const INK = token("--ink");
  const PAPER = token("--paper");
  const GRID = token("--led-green");

  const select = page.querySelector("[data-chart-metric]");
  const rangeButtons = page.querySelectorAll("[data-chart-range]");
  const readout = page.querySelector("[data-chart-readout]");
  const emptyBox = page.querySelector("[data-chart-empty]");
  const liveStatus = page.querySelector("[data-live-status]");
  const latestBody = page.querySelector("[data-latest-body]");
  const latestSection = page.querySelector("[data-latest-section]");

  const state = {
    metric: select.value,
    range: "1h",
    unit: "",
    clockOffset: 0, // server time minus browser time, from the chart-data response
    polling: true,
  };

  // --- Formatting -----------------------------------------------------------

  const numberFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3, useGrouping: false });

  function pad(n) {
    return String(n).padStart(2, "0");
  }

  function formatTick(ms) {
    const d = new Date(ms);
    if (state.range === "7d") {
      return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate();
    }
    return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  }

  function formatFull(ms) {
    const d = new Date(ms);
    return (
      d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate()) + " " +
      pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()) + ":" + pad(d.getUTCSeconds()) + " UTC"
    );
  }

  function withUnit(value) {
    return numberFormat.format(value) + (state.unit ? " " + state.unit : "");
  }

  function serverNow() {
    return Date.now() + state.clockOffset;
  }

  // --- The chart ------------------------------------------------------------

  const axisFont = { family: "Archivo", size: 12, weight: "600" };

  const chart = new window.Chart(page.querySelector("[data-chart-canvas]"), {
    type: "line",
    data: {
      datasets: [
        {
          data: [],
          borderColor: INK,
          borderWidth: 3,
          tension: 0, // straight segments, like a pen on paper
          fill: false,
          // Only the newest point is drawn: the recorder's pen.
          pointRadius: function (context) {
            return context.dataIndex === context.dataset.data.length - 1 ? 6 : 0;
          },
          pointHoverRadius: 6,
          pointStyle: "rect",
          pointBackgroundColor: INK,
          pointBorderColor: INK,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      parsing: false,
      normalized: true,
      animation: false, // switched on after the first draw, see loadChart()
      interaction: { mode: "nearest", axis: "x", intersect: false },
      scales: {
        x: {
          type: "linear",
          // Put ticks on whole multiples of the step (every 10 min, every
          // 3 h, or midnight UTC) instead of starting at the window's edge.
          afterBuildTicks: function (axis) {
            const step = TICK_STEP_MS[state.range];
            const ticks = [];
            for (let value = Math.ceil(axis.min / step) * step; value <= axis.max; value += step) {
              ticks.push({ value: value });
            }
            axis.ticks = ticks;
          },
          ticks: {
            color: INK,
            font: axisFont,
            maxRotation: 0,
            callback: function (value) {
              return formatTick(value);
            },
          },
          grid: { color: GRID, lineWidth: 2 },
          border: { color: INK, width: 3 },
        },
        y: {
          ticks: {
            color: INK,
            font: axisFont,
            callback: function (value) {
              return numberFormat.format(value);
            },
          },
          grid: { color: GRID, lineWidth: 2 },
          border: { color: INK, width: 3 },
          title: { display: false, text: "", color: INK, font: axisFont },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: PAPER,
          borderColor: INK,
          borderWidth: 3,
          cornerRadius: 0,
          titleColor: INK,
          bodyColor: INK,
          titleFont: axisFont,
          bodyFont: { family: "Archivo", size: 14, weight: "700" },
          displayColors: false,
          callbacks: {
            title: function (items) {
              return formatFull(items[0].parsed.x);
            },
            label: function (item) {
              return withUnit(item.parsed.y);
            },
          },
        },
      },
    },
  });

  function setWindow() {
    const end = serverNow();
    chart.options.scales.x.min = end - RANGE_MS[state.range];
    chart.options.scales.x.max = end;
  }

  function showEmpty(message) {
    emptyBox.hidden = !message;
    if (message) {
      emptyBox.querySelector("[data-chart-empty-text]").textContent = message;
    }
  }

  function updateReadout() {
    const points = chart.data.datasets[0].data;
    readout.textContent = points.length ? withUnit(points[points.length - 1].y) : "";
  }

  async function loadChart(animate) {
    if (!state.metric) {
      showEmpty("No readings yet. The chart starts as soon as the first reading arrives.");
      setWindow();
      chart.update("none");
      return;
    }
    const url = new URL(page.dataset.chartUrl, window.location.origin);
    url.searchParams.set("metric", state.metric);
    url.searchParams.set("range", state.range);
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) {
      showEmpty("The chart data could not be loaded. Refresh the page to try again.");
      return;
    }
    const data = await response.json();
    state.clockOffset = data.end - Date.now();
    state.unit = data.unit;
    chart.options.scales.y.title.text = data.unit;
    chart.options.scales.y.title.display = Boolean(data.unit);
    chart.data.datasets[0].data = data.points.map(function (point) {
      return { x: point[0], y: point[1] };
    });
    setWindow();
    showEmpty(data.points.length ? "" : "No readings of this metric in the selected time range.");
    updateReadout();
    // Animate only when the user changed something; never on page load,
    // and never when the user prefers reduced motion.
    chart.options.animation = reduceMotion ? false : { duration: 300 };
    chart.update(animate ? undefined : "none");
  }

  // A new reading of the charted metric arrives at the right edge.
  function appendReading(reading) {
    const points = chart.data.datasets[0].data;
    const x = Date.parse(reading.timestamp);
    if (points.length && x <= points[points.length - 1].x) {
      return; // already on the chart
    }
    points.push({ x: x, y: reading.value });
    setWindow();
    // Drop points that scrolled off the left edge.
    while (points.length && points[0].x < chart.options.scales.x.min) {
      points.shift();
    }
    state.unit = reading.unit || state.unit;
    showEmpty("");
    updateReadout();
    chart.update();
  }

  // --- Latest readings table and status -------------------------------------

  function cell(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) {
      element.className = className;
    }
    return element;
  }

  function renderLatest(readings) {
    const previous = {};
    latestBody.querySelectorAll("tr").forEach(function (row) {
      previous[row.dataset.metric] = row.dataset.timestamp;
    });
    const rows = readings.map(function (reading) {
      const row = document.createElement("tr");
      row.dataset.metric = reading.metric;
      row.dataset.timestamp = reading.timestamp;
      const header = cell("th", reading.metric);
      header.scope = "row";
      row.append(
        header,
        cell("td", numberFormat.format(reading.value), "value"),
        cell("td", reading.unit),
        cell("td", formatFull(Date.parse(reading.timestamp)).replace(" UTC", ""), "num nowrap")
      );
      // Only rows that changed since the last poll light up.
      const known = previous[reading.metric];
      if (known !== undefined && Date.parse(known) !== Date.parse(reading.timestamp)) {
        row.classList.add("is-new");
      }
      return row;
    });
    latestBody.replaceChildren.apply(latestBody, rows);
    latestSection.hidden = readings.length === 0;
    if (readings.length) {
      // Data has arrived, so the "send the first reading" instructions are done.
      page.querySelectorAll("[data-first-reading]").forEach(function (element) {
        element.hidden = true;
      });
    }
  }

  function renderStatus(status) {
    const labels = { online: "Online", offline: "Offline", never_seen: "Never seen" };
    page.querySelectorAll("[data-status]").forEach(function (element) {
      element.querySelector("[data-status-led]").className = "led led--" + status;
      element.querySelector("[data-status-label]").textContent = labels[status] || status;
    });
  }

  function addMetricOption(metric) {
    const exists = Array.prototype.some.call(select.options, function (option) {
      return option.value === metric;
    });
    if (exists) {
      return;
    }
    if (select.disabled) {
      select.replaceChildren();
      select.disabled = false;
    }
    const option = document.createElement("option");
    option.value = metric;
    option.textContent = metric;
    select.append(option);
  }

  async function poll() {
    if (!state.polling) {
      return;
    }
    try {
      const response = await fetch(page.dataset.latestUrl, { headers: { Accept: "application/json" } });
      if (response.status === 401 || response.status === 403) {
        state.polling = false;
        liveStatus.textContent = "Live updates stopped: your session has ended. Log in again to continue.";
        return;
      }
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      const data = await response.json();
      renderStatus(data.status);
      renderLatest(data.readings);
      data.readings.forEach(function (reading) {
        addMetricOption(reading.metric);
      });
      if (!state.metric && data.readings.length) {
        // The first data ever: start charting it.
        state.metric = select.value = data.readings[0].metric;
        await loadChart(true);
        return;
      }
      const charted = data.readings.find(function (reading) {
        return reading.metric === state.metric;
      });
      if (charted) {
        appendReading(charted);
      }
      liveStatus.textContent = "Live: checks for new readings every 5 seconds. Times are UTC.";
    } catch (error) {
      liveStatus.textContent = "Cannot reach the platform right now. Retrying every 5 seconds.";
    } finally {
      if (state.polling) {
        window.setTimeout(poll, POLL_INTERVAL_MS);
      }
    }
  }

  // --- Controls -------------------------------------------------------------

  select.addEventListener("change", function () {
    state.metric = select.value;
    loadChart(true);
  });

  rangeButtons.forEach(function (button) {
    button.addEventListener("click", function () {
      rangeButtons.forEach(function (other) {
        other.setAttribute("aria-pressed", String(other === button));
      });
      state.range = button.dataset.chartRange;
      loadChart(true);
    });
  });

  loadChart(false).finally(function () {
    window.setTimeout(poll, POLL_INTERVAL_MS);
  });
})();
