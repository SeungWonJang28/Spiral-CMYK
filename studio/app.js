"use strict";
const $ = (id) => document.getElementById(id);
const inks = "CMYK",
  root = document.documentElement;
const localize = (en, kr) => (ko ? kr : en);
let ko = (localStorage.getItem("language") || navigator.language).startsWith("ko");
let config,
  s,
  draft,
  t = 1,
  view = "art",
  format = "png",
  playing = false,
  first = true;
let zoom = 1,
  pan = [0, 0],
  drag = null,
  requestId = 0,
  timer,
  jobTimer,
  autoTimer,
  lastURL;
let version = 0,
  busy = false,
  pending = false,
  painting = false,
  again = false,
  startTime,
  startAt;
let exporting = false;
const svgNS = "http://www.w3.org/2000/svg";
for (let c = 0; c < 4; c++) {
  const path = document.createElementNS(svgNS, "path");
  let d = "";
  for (let i = 0; i <= 150; i++) {
    const a = i * 0.075 - (c * Math.PI) / 2,
      r = i * 0.148;
    d += (i ? "L" : "M") + Math.cos(a) * r + " " + Math.sin(a) * r;
  }
  path.setAttribute("d", d);
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", ["#008cae", "#df3070", "#e7a909", "#17231f"][c]);
  path.setAttribute("stroke-width", "2.2");
  path.setAttribute("stroke-linecap", "round");
  $("logo").append(path);
}
function element(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
async function api(url, data) {
  const res = await fetch(
    url,
    data === undefined ? {} : { method: "POST", body: data instanceof File ? data : JSON.stringify(data) },
  );
  if (!res.ok) throw Error(res.statusText);
  const value = await res.json();
  if (value.error) throw Error(value.error);
  return value;
}
let notice;
function fail(e) {
  $("loader").hidden = true;
  $("toast").hidden = false;
  $("toast").textContent = e.message;
  clearTimeout(notice);
  notice = setTimeout(() => ($("toast").hidden = true), 6500);
}
function track(n) {
  n.style.setProperty("--pos", (100 * (n.value - n.min)) / (n.max - n.min) + "%");
}
const groups = [
  [
    "Geometry",
    "나선 구조",
    [
      ["FRAME", "Framing", "그림 영역", { circle: ["Circle", "원형"], full: ["Full image", "전체 사진"] }],
      ["LANES", "Ink lanes", "색상 레인", { adaptive: ["Adaptive", "가변"], fixed: ["Fixed", "고정"] }],
      ["PITCH_MM", "Pitch", "선 간격", 0.35, 4, 0.01, " mm"],
      ["PAPER_MM", "Artwork size", "그림 크기", 50, 320, 1, " mm"],
      ["MARGIN", "Margin", "여백", 0, 0.15, 0.005, "%"],
    ],
  ],
  [
    "Ink & paper",
    "펜과 종이",
    [
      [
        "DEVICE",
        "Tool",
        "도구",
        { pen: ["Pen", "펜"], printer: ["Printer", "프린터"], ideal: ["Ideal", "이상적 조건"] },
      ],
      ["PAPER_ABSORPTION", "Absorption", "종이 흡수 지수", 0, 1, 0.01],
      ["PRESSURE", "Initial pressure", "초기 필압", 0.2, 1.8, 0.01, "×"],
      ["MIN_WIDTH_MM", "Minimum width", "최소 선폭", 0, 0.3, 0.001, " mm"],
      ["MAX_WIDTH_MM", "Maximum width", "최대 선폭", 0.05, 2.5, 0.01, " mm"],
      ["SPEED_MM_S", "Pen speed", "펜 속도", 5, 120, 1, " mm/s"],
      ["PRINTER_DPI", "Printer DPI", "프린터 DPI", 100, 2400, 10],
      ["PAPER", "Paper color", "종이색", "color"],
      ["ALLOW_OVERPRINT", "Allow overprint", "레인 밖 중첩 허용"],
    ],
  ],
  [
    "Color & detail",
    "색차와 디테일",
    [
      ["OPTIMIZE", "Optimize ink coverage", "잉크 점유율 최적화"],
      ["DETAIL_WEIGHT", "Edge protection", "윤곽 보존", 0, 1, 0.05],
      ["TONE", "Initial tone", "초기 명암", 0.2, 1.4, 0.01],
      ["VIEW_SIGMA_MM", "Viewing blur", "관찰 필터", 0.1, 2, 0.05, " mm"],
      ["ITERATIONS", "Export iterations", "저장 시 반복 횟수", 0, 16, 1],
    ],
  ],
  [
    "Playback",
    "재생 설정",
    [
      ["SECONDS", "Total duration", "총 재생 시간", 4, 180, 1, " s"],
      ["ZOOM_START", "Starting field", "시작 시 보이는 범위", 0.04, 0.6, 0.005, "%"],
    ],
  ],
];
const outputFields = [
  ["SIZE", "PNG size (long side)", "PNG 긴 변", 512, 6144, 1, " px"],
  ["NATIVE_SIZE", "Match larger sources up to limit", "큰 원본에 맞춰 자동 확대"],
  ["SAMPLES", "Samples per axis", "한 축의 표본 수", 1, 8, 1],
  ["AUTO_SAMPLE", "Protect thin lines", "얇은 선 자동 보호"],
  ["SAVE_PATHS", "Save stroke data (.npz)", "경로 데이터 저장 (.npz)"],
  ["MOVIE_SIZE", "Movie size", "영상 긴 변", 320, 3840, 2, " px"],
  ["FPS", "Frames per second", "초당 프레임", 12, 60, 1],
  [
    "MOVIE_PRESET",
    "Encoding speed",
    "인코딩 속도",
    { veryfast: ["Fast", "빠르게"], medium: ["Balanced", "균형"], slow: ["Compact", "용량 우선"] },
  ],
  ["EXPORT_BOTH", "Save both play modes", "두 모드 모두 저장"],
  ["MOVIE_CRF", "CRF · lower is sharper", "CRF · 낮을수록 선명", 10, 28, 1],
];
function field(box, [key, en, kr, a, b, step, unit], out = false) {
  const range = typeof a === "number";
  const row = element("label", undefined, range ? "range" : "field");
  row.id = "field-" + key;
  row.append(element("span", localize(en, kr)));
  const input = element(typeof a === "object" ? "select" : "input");
  input.id = key;
  if (range) {
    input.type = "range";
    input.min = a;
    input.max = b;
    input.step = step;
    const val = element("output");
    row.append(val);
    input.value = s[key];
    const refresh = () => {
      track(input);
      val.textContent = unit === "%" ? (+input.value * 100).toFixed(1) + "%" : input.value + (unit || "");
    };
    input.oninput = () => {
      refresh();
      s[key] = +input.value;
      changed(key, out);
    };
    refresh();
  } else if (a === "color") {
    input.type = "color";
    input.value = s[key];
    input.oninput = () => {
      s[key] = key === "BASE_INK" ? +input.value : input.value;
      changed(key, out);
    };
  } else if (a) {
    for (const [v, label] of Object.entries(a)) input.add(new Option(localize(...label), v));
    input.value = s[key];
    input.onchange = () => {
      s[key] = key === "BASE_INK" ? +input.value : input.value;
      changed(key, out);
    };
  } else {
    input.type = "checkbox";
    input.checked = s[key];
    input.onchange = () => {
      s[key] = input.checked;
      changed(key, out);
    };
  }
  row.append(input);
  box.append(row);
}
function changed(key, out) {
  if (out) {
    if (key === "FDM_DISTANCE_MM" && $("plateView").value !== "eye") $("plateView").value = "eye";
    estimate();
    return;
  }
  if (key === "FRAME") {
    fit();
    $("thumb").src = sourceURL();
  }
  if (key === "DEVICE") toolFields();
  schedule();
}
function toolFields() {
  for (const [k, show] of [
    ["PAPER_ABSORPTION", s.DEVICE !== "ideal"],
    ["SPEED_MM_S", s.DEVICE === "pen"],
    ["PRINTER_DPI", s.DEVICE === "printer"],
  ]) {
    $("field-" + k).style.display = show ? "" : "none";
  }
}
function controls() {
  root.lang = ko ? "ko" : "en";
  for (const n of document.querySelectorAll("[data-ko]")) {
    if (!n.dataset.en) n.dataset.en = n.textContent;
    n.textContent = ko ? n.dataset.ko : n.dataset.en;
  }
  $("lang").textContent = ko ? "EN" : "한국어";
  const open = [...$("controls").children].map((x) => x.open);
  $("controls").replaceChildren();
  $("inks").replaceChildren();
  groups.forEach(([en, kr, fields], ix) => {
    const box = element("details");
    box.open = open[ix] ?? ix < 2;
    box.append(element("summary", localize(en, kr)));
    fields.forEach((f) => field(box, f));
    $("controls").append(box);
  });
  toolFields();
  [...inks].forEach((c, i) => {
    const label = element("label", c, "ink"),
      picker = element("input");
    picker.type = "color";
    picker.value = s.INKS[i];
    picker.setAttribute("aria-label", c);
    picker.oninput = () => {
      s.INKS[i] = picker.value;
      schedule();
    };
    const v = element("output", "—");
    v.id = "ink" + i;
    label.append(picker, v);
    $("inks").append(label);
  });
  $("order").value = s.COLOR_ORDER;
  $("follow").checked = s.FOLLOW;
  modeButtons();
  outputControls();
  info();
}
function outputControls() {
  $("exportControls").replaceChildren();
  const modelFields = [
    ["FDM_DIAMETER", "Diameter / long edge", "지름 / 긴 변", 35, 250, 1, " mm"],
    ["NOZZLE_MM", "Nozzle", "노즐", 0.2, 0.8, 0.2, " mm"],
    ["FDM_PITCH_FACTOR", "Pitch / bead width", "피치 ÷ 비드 폭", 4.5, 16, 0.5],
    ["BASE_MM", "Backing", "받침 두께", 0.4, 5, 0.1, " mm"],
    ["RELIEF_MM", "Color height", "컬러층 높이", 0.1, 2, 0.1, " mm"],
    [
      "BASE_INK",
      "Backing filament",
      "받침 필라멘트",
      { 0: ["Cyan", "시안"], 1: ["Magenta", "마젠타"], 2: ["Yellow", "옐로"], 3: ["Black", "검정"] },
    ],
    ["FDM_OPTICAL", "Optimize reflected color", "반사색 역최적화"],
    [
      "FDM_FINISH",
      "Surface finish",
      "표면 마감",
      { matte: ["Matte", "무광"], satin: ["Satin", "반광"], glossy: ["Glossy", "유광"] },
    ],
    ["FDM_LIGHT_STUDY", "Compare 8 light directions", "조명 8방향 비교 보고서"],
    ["FDM_COMPARE", "Include 1 & 3 mm mosaics", "1·3mm 모자이크 비교도 생성"],
  ];
  const fields =
    format === "3mf"
      ? modelFields
      : format === "svg"
        ? [outputFields[4]]
        : format === "mp4"
          ? outputFields
          : outputFields.slice(0, 5);
  fields.forEach((f) => field($("exportControls"), f, true));
  if (format === "3mf") {
    const detail = element("details");
    detail.append(element("summary", localize("Filament, light & vision", "필라멘트 · 조명 · 시선")));
    const colors = element("div", undefined, "spools");
    [...inks].forEach((label, i) => {
      const row = element("label", label);
      const input = element("input");
      input.type = "color";
      input.value = s.FILAMENT_COLORS[i];
      input.oninput = () => {
        s.FILAMENT_COLORS[i] = input.value;
        estimate();
      };
      row.append(input);
      colors.append(row);
    });
    detail.append(colors);
    [
      ["FDM_LAYER_MM", "Sliced layer", "슬라이서 레이어 높이", 0.05, 0.6, 0.01, " mm"],
      ["FDM_OPACITY", "Optical density", "광학 농도 배율", 0.1, 3, 0.05],
      ["FDM_SCATTER_MM", "Light scatter", "횡방향 빛 확산", 0, 0.5, 0.005, " mm"],
      ["FDM_ANISOTROPY", "Directional gloss", "결 방향 광택", 0, 0.9, 0.01],
      ["FDM_LIGHT", "Light color", "광원색", "color"],
      ["FDM_LIGHT_ANGLE", "Light tilt", "광원 기울기", 0, 85, 1, "°"],
      ["FDM_LIGHT_AZIMUTH", "Light azimuth", "광원 방위각", 0, 360, 1, "°"],
      ["FDM_AMBIENT", "Ambient light", "주변광", 0, 1, 0.01, "%"],
      ["FDM_VIEW_ANGLE", "Eye tilt", "시선 기울기", 0, 85, 1, "°"],
      ["FDM_VIEW_AZIMUTH", "Eye azimuth", "시선 방위각", 0, 360, 1, "°"],
      ["FDM_DISTANCE_MM", "Viewing distance", "관찰 거리", 200, 6000, 50, " mm"],
    ].forEach((f) => field(detail, f, true));
    $("exportControls").append(detail);
  }
  estimate();
}
let plateTimer,
  plateVersion = 0,
  plateUrl,
  platePending = false,
  plateBusy = false;
function updatePlate() {
  const visible = format === "3mf" && $("exportPanel").open;
  $("model").hidden = !visible;
  $("exportPanel").classList.toggle("wide", visible);
  clearTimeout(plateTimer);
  plateVersion++;
  platePending = false;
  if (!visible || !draft) return;
  $("plate").style.opacity = 0.5;
  plateTimer = setTimeout(() => {
    platePending = true;
    drawPlate();
  }, 170);
}
async function drawPlate() {
  if (plateBusy || !platePending) return;
  const id = plateVersion;
  platePending = false;
  plateBusy = true;
  try {
    const res = await fetch("plate", {
      method: "POST",
      body: JSON.stringify({ ...payload(), ticket: draft.ticket, observation: $("plateView").value }),
    });
    if (!res.headers.get("Content-Type").includes("image/png")) throw Error((await res.json()).error);
    const blob = await res.blob();
    if (id !== plateVersion) return;
    if (plateUrl) URL.revokeObjectURL(plateUrl);
    $("plate").src = plateUrl = URL.createObjectURL(blob);
    $("plate").style.opacity = 1;
  } catch (e) {
    if (id === plateVersion) {
      $("estimate").textContent = e.message;
      $("plate").style.opacity = 0;
      $("render").disabled = true;
    }
  } finally {
    plateBusy = false;
    if (platePending) drawPlate();
  }
}
function estimate() {
  updatePlate();
  $("render").disabled = exporting;
  if (format === "3mf") {
    const pitch = Math.max(
      (s.PITCH_MM * s.FDM_DIAMETER) / s.PAPER_MM,
      1.15 * s.NOZZLE_MM * s.FDM_PITCH_FACTOR,
    );
    $("estimate").textContent =
      s.FRAME === "circle"
        ? localize("Pitch ", "피치 ") +
          pitch.toFixed(2) +
          " mm · " +
          localize(
            "Simulated PLA. Verify layers, printer and filament slots.",
            "PLA 시뮬레이션. 슬라이서에서 층 높이와 장비, 필라멘트 순서를 확인하세요.",
          )
        : localize(
            "Rectangular plate · Verify tower clearance and thin edges.",
            "직사각형 받침 · 타워 간격과 가장자리 선폭을 확인하세요.",
          );
    {
      const full = s.FRAME === "full",
        dims = draft?.source || [1, 1],
        mm = dims.map((v) => (s.FDM_DIAMETER * v) / Math.max(...dims));
      const turns = full
        ? Math.hypot(...mm) / (2 * pitch) + 1
        : (s.FDM_DIAMETER / 2 - s.NOZZLE_MM) / pitch - 1.4;
      $("estimate").textContent =
        (full ? mm.map((x) => x.toFixed(1)).join(" × ") : "Ø " + s.FDM_DIAMETER) +
        " × " +
        (s.BASE_MM + s.RELIEF_MM).toFixed(2) +
        " mm · " +
        turns.toFixed(1) +
        localize(" turns · ", "회전 · ") +
        $("estimate").textContent;
      if (
        [s.RELIEF_MM, s.BASE_MM].some(
          (v) => Math.abs(v / s.FDM_LAYER_MM - Math.round(v / s.FDM_LAYER_MM)) > 1e-5,
        )
      )
        $("estimate").textContent += localize(
          " Thickness falls between layers.",
          " 두께가 층 높이의 배수가 아닙니다.",
        );
      if (s.FDM_DIAMETER > 230)
        $("estimate").textContent += localize(
          " Check tower clearance and bed edges.",
          " 타워 간격과 베드 가장자리를 확인하세요.",
        );
    }
    return;
  }
  if (format === "html") {
    $("estimate").textContent = localize(
      "One interactive file with ink controls, local coverage and color error. It contains image previews. Share deliberately.",
      "잉크별 보기와 영역별 점유율, 색차를 한 HTML 파일에 담습니다. 공유 시 작품 미리보기도 함께 전달됩니다.",
    );
    return;
  }
  if (format === "svg") {
    $("estimate").textContent = localize(
      "Four centerline layers. Pen pressure is stored only in the optional NPZ.",
      "중심선 4개 레이어. 필압은 선택한 NPZ 파일에만 기록됩니다.",
    );
    return;
  }
  const base = draft?.source ? Math.max(...draft.source) : 0;
  const n = s.NATIVE_SIZE ? Math.max(s.SIZE, Math.min(config.nativeLimit, base)) : s.SIZE;
  $("estimate").textContent =
    localize("Expected long side", "예상 긴 변") +
    " · " +
    n +
    " px   /   " +
    Math.round((n * (1 - 2 * s.MARGIN) * 25.4) / s.PAPER_MM) +
    " ppi";
}
function info() {
  if (!draft) return;
  $("turns").textContent = draft.turns.toFixed(1) + localize(" turns", " 회전");
  $("error").textContent = "ΔE00  " + draft.score.map((x) => x.toFixed(2)).join(" → ");
  [...inks].forEach((c, i) => ($("ink" + i).value = draft.coverage[c].toFixed(1) + "%"));
}
function modeButtons() {
  document
    .querySelectorAll("[data-mode]")
    .forEach((b) => b.classList.toggle("on", b.dataset.mode === s.PLAY_MODE));
  $("order").disabled = s.PLAY_MODE !== "sequential";
}
const sourceURL = () => "source?key=" + $("source").value + "&crop=" + s.FRAME;
const payload = () => ({ source: $("source").value, settings: s, format });
function schedule(wait = 340) {
  stop();
  version++;
  requestId++;
  clearTimeout(timer);
  pending = false;
  $("loader").hidden = false;
  $("inspect").disabled = $("showExport").disabled = true;
  timer = setTimeout(() => {
    pending = true;
    compute();
  }, wait);
}
async function compute() {
  if (busy || !pending) return;
  busy = true;
  pending = false;
  const id = version;
  try {
    const result = await api("preview", payload());
    if (id !== version) return;
    draft = result;
    t = 1;
    $("loader").hidden = true;
    $("inspect").disabled = $("showExport").disabled = false;
    info();
    estimate();
    await paint();
    if (first && config.autoplay && id === version)
      autoTimer = setTimeout(() => {
        if (view === "art") play();
      }, 2200);
    first = false;
  } catch (e) {
    if (id === version) fail(e);
  } finally {
    busy = false;
    if (pending) compute();
  }
}
function fit() {
  zoom = 1;
  pan = [0, 0];
  place();
}
function place() {
  const stage = $("stage"),
    art = $("art"),
    paper = $("paper");
  let ratio = (art.naturalWidth || 1) / (art.naturalHeight || 1);
  const w = Math.min(stage.clientWidth - 24, (stage.clientHeight - 16) * ratio) * zoom;
  for (let i = 0; i < 2; i++) {
    const lim = Math.max(0, ((i ? w / ratio : w) - (i ? stage.clientHeight : stage.clientWidth)) / 2 + 12);
    pan[i] = Math.max(-lim, Math.min(lim, pan[i]));
  }
  paper.style.width = w + "px";
  paper.style.height = w / ratio + "px";
  paper.style.transform = "translate(calc(-50% + " + pan[0] + "px),calc(-50% + " + pan[1] + "px))";
  paper.style.cursor = zoom > 1 ? "grab" : "zoom-in";
  $("fit").textContent = zoom === 1 ? localize("Fit", "맞춤") : Math.round(zoom * 100) + "%";
}
function changeZoom(r) {
  stop();
  zoom = Math.min(5, Math.max(1, zoom * r));
  place();
}
function updateTime() {
  $("time").value = Math.round(t * 10000);
  track($("time"));
  $("elapsed").textContent = Math.round(t * s.SECONDS) + " / " + s.SECONDS + "s";
}
async function paint() {
  if (!draft) return;
  if (painting) {
    again = true;
    return;
  }
  painting = true;
  const id = ++requestId;
  updateTime();
  try {
    const url =
      view === "source"
        ? sourceURL()
        : "frame?" +
          new URLSearchParams({
            id: draft.ticket,
            t: view === "art" ? t : 1,
            view,
            mode: s.PLAY_MODE,
            order: s.COLOR_ORDER,
            follow: Number(s.FOLLOW),
          });
    const response = await fetch(url);
    if (response.headers.get("Content-Type") === "application/json")
      throw Error((await response.json()).error);
    if (!response.ok) throw Error("Preview unavailable");
    const blob = await response.blob();
    if (id !== requestId) return;
    if (lastURL) URL.revokeObjectURL(lastURL);
    $("art").src = lastURL = URL.createObjectURL(blob);
    const values = response.headers.get("X-Coverage");
    if (values) values.split(",").forEach((x, i) => ($("ink" + i).value = Number(x).toFixed(1) + "%"));
    const channel = response.headers.get("X-Stage");
    $("state").textContent = channel
      ? channel + "   ·   " + response.headers.get("X-Turn") + localize(" turns", " 회전")
      : $("views").querySelector(".on").textContent;
    $("zoomStatus").textContent = localize("Preview", "미리보기") + "  " + draft.dimensions.join(" × ");
  } catch (e) {
    if (id === requestId) {
      stop();
      fail(e);
    }
  } finally {
    painting = false;
    if (again) {
      again = false;
      paint();
    }
  }
}
function stop() {
  clearTimeout(autoTimer);
  playing = false;
  $("play").innerHTML = '<svg viewBox="0 0 20 20"><path d="M6 3l11 7-11 7z"/></svg>';
  $("play").ariaLabel = localize("Play", "재생");
}
function tab(v) {
  view = v;
  document
    .querySelectorAll("[data-view]")
    .forEach((b) => b.classList.toggle("on", b.dataset.view === view));
}
let ticker = 0;
function play() {
  if (!draft || !$("loader").hidden) return;
  if (playing) {
    stop();
    return;
  }
  clearTimeout(autoTimer);
  tab("art");
  fit();
  playing = true;
  $("play").innerHTML = '<svg viewBox="0 0 20 20"><path d="M5 3h4v14H5zM12 3h4v14h-4z"/></svg>';
  $("play").ariaLabel = localize("Pause", "정지");
  startAt = t >= 1 ? 0 : t;
  startTime = performance.now();
  cancelAnimationFrame(ticker);
  function tick() {
    if (!playing) return;
    if (!painting) {
      t = Math.min(
        1,
        startAt + ((performance.now() - startTime) * parseFloat($("speed").value)) / (s.SECONDS * 1000),
      );
      paint();
      if (t >= 1) {
        stop();
        return;
      }
    }
    ticker = requestAnimationFrame(tick);
  }
  tick();
}
async function upload(file) {
  if (!file) return;
  stop();
  try {
    const { key, label } = await api("upload?name=" + encodeURIComponent(file.name), file);
    $("source").add(new Option(label, key));
    $("source").value = key;
    $("source").onchange();
  } catch (e) {
    fail(e);
  }
}
async function checkJob(status) {
  try {
    const job = status || (await api("job"));
    if (job.state === "running") {
      $("job").textContent = job.message;
      jobTimer = setTimeout(() => checkJob(), 700);
      return;
    }
    exporting = false;
    $("render").disabled = exporting;
    $("showExport").querySelector("span").textContent = localize("Export", "내보내기");
    if (job.state === "error") {
      $("job").textContent = job.message;
      return;
    }
    if (job.state !== "done") return;
    $("job").replaceChildren(
      element(
        "div",
        localize("Saved", "저장 완료") +
          " · " +
          (job.kind === "3mf"
            ? localize("FDM simulation", "필라멘트 시뮬레이션")
            : job.quality.actual_px + " px") +
          "   /   ΔE00 " +
          job.score.map((x) => x.toFixed(2)).join(" → "),
      ),
    );
    for (const [name, key] of Object.entries(job.links)) {
      const link = element("a", name);
      link.href = "file?key=" + key;
      link.download = name;
      $("job").append(link);
      if (name === "proof.html") {
        const open = element("a", localize("Open proof ↗", "분석 열기 ↗"));
        open.target = "_blank";
        open.rel = "noopener";
        open.href = "report?key=" + key;
        $("job").append(open);
      }
    }
    $("job").append(element("div", job.folder));
    job.quality.warnings.forEach((w) => $("job").append(element("div", w)));
    $("showExport").querySelector("span").textContent = localize("Export", "내보내기") + " ✓";
  } catch (e) {
    exporting = false;
    $("render").disabled = false;
    $("showExport").querySelector("span").textContent = localize("Export", "내보내기");
    $("job").textContent = e.message;
  }
}
function permutations(str) {
  return str.length ? [...str].flatMap((c) => permutations(str.replace(c, "")).map((r) => c + r)) : [""];
}
async function init() {
  $("inspect").disabled = $("showExport").disabled = true;
  config = await api("config");
  s = structuredClone(config.settings);
  for (const [key, label] of Object.entries(config.sources)) $("source").add(new Option(label, key));
  $("source").value = config.initial;
  permutations(inks).forEach((name) => $("order").add(new Option(name, name)));
  controls();
  updateTime();
  $("thumb").src = sourceURL();
  $("art").src = sourceURL();
  $("art").onload = place;
  new ResizeObserver(place).observe($("stage"));
  $("source").onchange = () => {
    tab("art");
    fit();
    $("thumb").src = sourceURL();
    $("art").src = sourceURL();
    schedule(0);
  };
  $("upload").onclick = () => $("file").click();
  $("file").onchange = () => {
    upload($("file").files[0]);
    $("file").value = "";
  };
  document.ondragover = (e) => {
    e.preventDefault();
    $("stage").classList.add("drag");
  };
  document.ondragleave = () => $("stage").classList.remove("drag");
  document.ondrop = (e) => {
    e.preventDefault();
    $("stage").classList.remove("drag");
    upload(e.dataTransfer.files[0]);
  };
  $("lang").onclick = () => {
    ko = !ko;
    localStorage.setItem("language", ko ? "ko" : "en");
    controls();
    place();
    paint();
  };
  $("reset").onclick = () => {
    s = structuredClone(config.settings);
    controls();
    tab("art");
    fit();
    schedule(0);
  };
  document.querySelectorAll("[data-view]").forEach(
    (b) =>
      (b.onclick = () => {
        stop();
        tab(b.dataset.view);
        fit();
        paint();
      }),
  );
  $("more").onclick = () => changeZoom(1.5);
  $("less").onclick = () => changeZoom(1 / 1.5);
  $("fit").onclick = fit;
  $("paper").onpointerdown = (e) => {
    drag = [e.clientX, e.clientY, ...pan];
    $("paper").setPointerCapture(e.pointerId);
  };
  $("paper").onpointermove = (e) => {
    if (!drag) return;
    pan = [drag[2] + e.clientX - drag[0], drag[3] + e.clientY - drag[1]];
    place();
  };
  $("paper").onpointerup = (e) => {
    if (drag && Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) < 4)
      zoom === 1 ? changeZoom(2.5) : fit();
    drag = null;
  };
  $("paper").onpointercancel = () => (drag = null);
  $("play").onclick = play;
  $("restart").onclick = () => {
    stop();
    t = 0;
    play();
  };
  $("time").oninput = () => {
    stop();
    t = +$("time").value / 10000;
    tab("art");
    updateTime();
    paint();
  };
  $("speed").onchange = () => {
    startTime = performance.now();
    startAt = t;
  };
  $("order").onchange = () => {
    s.COLOR_ORDER = $("order").value;
    $("restart").click();
  };
  $("follow").onchange = () => {
    s.FOLLOW = $("follow").checked;
    paint();
  };
  document.querySelectorAll("[data-mode]").forEach(
    (b) =>
      (b.onclick = () => {
        s.PLAY_MODE = b.dataset.mode;
        modeButtons();
        $("restart").click();
      }),
  );
  document.onkeydown = (e) => {
    if (!e.target.closest("button,input,select,dialog") && !$("exportPanel").open && e.code === "Space") {
      e.preventDefault();
      play();
    }
  };
  $("inspect").onclick = () => {
    stop();
    window.open("inspect?id=" + draft.ticket, "_blank", "noopener");
  };
  $("showExport").onclick = () => {
    stop();
    $("exportPanel").showModal();
    estimate();
  };
  $("plateView").onchange = updatePlate;
  $("exportPanel").onclose = updatePlate;
  $("close").onclick = () => $("exportPanel").close();
  document.querySelectorAll("[data-format]").forEach(
    (b) =>
      (b.onclick = () => {
        format = b.dataset.format;
        document.querySelectorAll("[data-format]").forEach((k) => k.classList.toggle("on", b === k));
        outputControls();
      }),
  );
  $("render").onclick = async () => {
    if (exporting) return;
    exporting = true;
    $("job").textContent = localize("Preparing…", "준비 중…");
    $("render").disabled = true;
    $("showExport").querySelector("span").textContent = localize("Rendering…", "저장 중…");
    try {
      await checkJob(await api("export", payload()));
    } catch (e) {
      exporting = false;
      $("render").disabled = false;
      $("showExport").querySelector("span").textContent = localize("Export", "내보내기");
      $("job").textContent = e.message;
    }
  };
  schedule(0);
}
init().catch(fail);
