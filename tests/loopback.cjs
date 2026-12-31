// Simulate host actions against an isolated Python demo server using an ephemeral test port.
const vm = require("node:vm"),
  fs = require("node:fs"),
  assert = require("node:assert/strict")
const api = vm.createContext({})
const dir = "plugins/isle.mijia/"
vm.runInContext(fs.readFileSync(dir + "main.js", "utf8"), api)
const manifest = JSON.parse(fs.readFileSync(dir + "plugin.json", "utf8"))
const url = new URL(manifest.loopbackDefaultUrl)
url.port = process.argv[2]
const headers = { Authorization: "Bearer local-js-test", "Content-Type": "application/json" }
const input = { storage: {}, settings: {} }
async function read() {
  const response = await fetch(url, { headers })
  assert.ok(response.ok)
  input.source = { status: "ready", text: await response.text() }
  input.now = Date.now()
  return JSON.parse(input.source.text)
}
async function click(id, lastWrite) {
  const out = api.action({ ...input, action: { id, form: {}, lastWrite } })
  input.storage = out.storage
  if (out.request) {
    assert.equal(lastWrite, undefined)
    const path = manifest.writeSources.find((s) => s.key === out.request.key).path
    const r = await fetch(new URL(path, url), {
      headers,
      method: out.request.method,
      body: JSON.stringify(out.request.body),
    })
    assert.equal(r.status, 202)
    return click(id, { status: r.status, body: await r.json() })
  }
  return out
}
async function test() {
  await read()
  input.storage = api.refresh(input).storage
  for (const id of ["dev_d1", "attr_p2_2", "step_1", "apply"]) await click(id)
  assert.equal(input.storage.view, "writeconfirm")
  assert.equal(input.storage.pending, undefined)
  const result = await click("confirmwrite")
  assert.equal(input.storage.pending, undefined)
  assert.ok(result.canvas.nodes.some(n => n.text === "26.5℃"))
  for (let n = 0; n < 35; n++) {
    const data = await read()
    if (data.receipt?.state === "confirmed" && data.devices[1].values[1] === 26.5) {
      const refreshed = api.refresh(input)
      assert.equal(refreshed.storage.pending, undefined)
      assert.ok(refreshed.canvas.nodes.some((n) => n.text === "26.5℃"))
      return
    }
    await new Promise((done) => setTimeout(done, 50))
  }
  throw Error("device readback timed out")
}
test().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
