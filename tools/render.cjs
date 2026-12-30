// Render the exact Daozai canvas nodes for regression previews and the package cover.
const { createCanvas, Path2D, GlobalFonts } = require("@napi-rs/canvas")
const fs = require("node:fs")
const vm = require("node:vm")
GlobalFonts.registerFromPath("C:/Windows/Fonts/msyh.ttc", "Yahei")
GlobalFonts.registerFromPath("C:/Windows/Fonts/msyhbd.ttc", "Yahei Bold")
const dir = "plugins/isle.mijia/"
const api = vm.createContext({})
vm.runInContext(fs.readFileSync(dir + "main.js", "utf8"), api)
const mock = JSON.parse(fs.readFileSync("_work/mock.json", "utf8"))
const input = { source: mock.sources.default, now: Date.now(), settings: { price: "0.58" }, storage: {} }
const png = (surface, path) => fs.writeFileSync(path, surface.toBuffer("image/png"))
function draw(ctx, nodes) {
  for (const node of nodes) {
    const n = node
    ctx.save()
    ctx.globalAlpha = n.opacity ?? 1
    if (n.fill?.linear) {
      const g = ctx.createLinearGradient(...n.fill.linear.flat())
      for (const [at, col] of n.fill.stops) g.addColorStop(at, col)
      ctx.fillStyle = g
    } else ctx.fillStyle = n.fill || "#fff"
    ctx.strokeStyle = n.stroke || "#fff"
    ctx.lineWidth = n.width || 1
    ctx.lineCap = n.cap || "round"
    ctx.lineJoin = "round"
    if (n.group) {
      ctx.translate(...n.translate)
      ctx.scale(n.scale || 1, n.scale || 1)
      draw(ctx, n.group)
    } else if (n.text != null) {
      ctx.font = n.size + 'px "' + (n.weight >= 600 ? "Yahei Bold" : "Yahei") + '"'
      ctx.textAlign = n.align || "left"
      let text = n.text
      if (n.max_width && ctx.measureText(text).width > n.max_width) {
        while (text && ctx.measureText(text + "…").width > n.max_width) text = text.slice(0, -1)
        text += "…"
      }
      ctx.fillText(text, ...n.at)
    } else {
      let p = new Path2D(n.path || "")
      if (n.rect) p.roundRect(...n.rect, n.r || 0)
      if (n.circle) p.arc(...n.circle, 0, 2 * Math.PI)
      if (n.line) {
        p.moveTo(n.line[0], n.line[1])
        p.lineTo(n.line[2], n.line[3])
      }
      if (n.fill) ctx.fill(p)
      if (n.stroke) ctx.stroke(p)
    }
    ctx.restore()
  }
}
function page(name, state) {
  const c = api.refresh({ ...input, storage: state }).canvas
  const out = createCanvas(774, c.height * 2),
    ctx = out.getContext("2d")
  ctx.scale(2, 2)
  draw(ctx, c.nodes)
  png(out, "_work/" + name + ".png")
  return out
}
const home = page("home", {})
const detail = page("detail", { view: "device", selected: "d1" })
page("energy", { view: "energy" })
page("settings", { view: "settings" })
const states = JSON.parse(fs.readFileSync("_work/states.json", "utf8"))
for (const name of [
  "board", "climate", "writeconfirm", "sorting", "dense", "compact", "largeCards",
  "temperature",
  "mode",
  "action",
  "color",
  "scenes",
  "confirm",
  "search",
  "metric",
  "alias",
  "kind",
])
  page(name, states[name])
const out = createCanvas(832, 468),
  ctx = out.getContext("2d")
ctx.scale(0.65, 0.65)
const gradient = ctx.createLinearGradient(0, 0, 1280, 720)
gradient.addColorStop(0, "#102E32")
gradient.addColorStop(1, "#176756")
ctx.fillStyle = gradient
ctx.fillRect(0, 0, 1280, 720)
for (let r = 310; r < 1150; r += 84) {
  ctx.beginPath()
  ctx.arc(970, 360, r, 0, 2 * Math.PI)
  ctx.lineWidth = 1.4
  ctx.strokeStyle = "#99F0D724"
  ctx.stroke()
}
draw(ctx, [
  { rect: [78, 155, 100, 100], r: 30, fill: "#76F0C8" },
  {
    path: "M101 201 L128 179 L155 201 V226 Q155 232 149 232 H107 Q101 232 101 226 Z M116 205 V212 Q128 225 140 212 V205",
    stroke: "#123E38",
    width: 6,
  },
  { text: "米家", size: 102, weight: 700, at: [72, 385], fill: "#F5FFFA" },
  { text: "岛仔智能家居控制面板", size: 33, at: [80, 455], fill: "#BCE6D8" },
  { text: "设 备    /    场 景    /    用 电", size: 22, at: [81, 556], fill: "#76F0C8", weight: 700 },
])
ctx.shadowBlur = 54
ctx.shadowColor = "#001B2080"
ctx.shadowOffsetY = 20
ctx.drawImage(home, 531, Math.round((720 - home.height * 0.86) / 2), home.width * 0.86, home.height * 0.86)
png(out, dir + "cover.png")
const logo = createCanvas(256, 256),
  pen = logo.getContext("2d")
pen.scale(2.56, 2.56)
draw(pen, [
  { rect: [0, 0, 100, 100], r: 27, fill: "#73E7BE" },
  {
    path: "M21 45L50 21L79 45V73Q79 79 73 79H27Q21 79 21 73Z M37 48V55Q50 70 63 55V48",
    stroke: "#102329",
    width: 6,
  },
])
png(logo, "bridge/icon.png")
