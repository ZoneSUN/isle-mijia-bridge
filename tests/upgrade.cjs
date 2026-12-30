// Synthetic saved layouts from the public and local plugins. Never open real user profiles.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const vm = require("node:vm")
const api = vm.createContext({})
vm.runInContext(fs.readFileSync("plugins/isle.mijia/main.js", "utf8"), api)
const data = JSON.parse(JSON.parse(fs.readFileSync("_work/mock.json", "utf8")).sources.default.text)
const now = Date.now()
const live = { ...data, demo: false, account: "household-A", at: Math.floor(now / 1000) }
const run = (storage, payload, id) => {
  const input = { now, storage: structuredClone(storage), settings: {},
    source: { status: "ready", text: JSON.stringify(payload) } }
  return id ? api.action({ ...input, action: { id } }) : api.refresh(input)
}
for (const version of ["1.4.3", "1.5.0"]) {
  const settings = { account: live.account, home: "main", layouts: {list: 6}, fav:["d1"],
    orders: {main:["d1","d0"]}, boards:{main:{items:[{key:"temp"}], pair:false}},
    alias:{d1:"测试空调"}, metric:{d1:"p2_2"} }
  if (version === "1.5.0") settings.climateSources = {main:{temp:"d4",humidity:"d4"}}
  const loaded = run({...settings, ref:"old", pending:{id:"d0", value:true}}, live)
  assert.equal(loaded.request, undefined)
  assert.equal(loaded.storage.pending, undefined)
  const demo = run(loaded.storage, data)
  assert.equal(demo.storage.alias.d1, undefined)
  const restored = run(demo.storage, live)
  for (const [key, value] of Object.entries(settings)) {
    assert.deepEqual(structuredClone(loaded.storage[key]), value)
    assert.deepEqual(structuredClone(restored.storage[key]), value)
  }
  const changed = run(loaded.storage, {...live, account:"household-B"}, "off_d0")
  assert.equal(changed.request, undefined)
  assert.equal(changed.storage.alias.d1, undefined)
  assert.equal(changed.storage.climateSources, undefined)
  const legacy = run(settings, {...live, snapshotId:undefined, complete:undefined}, "off_d0")
  assert.equal(legacy.request, undefined)
  assert.ok(JSON.stringify(legacy.canvas).includes("当前只读"))
  console.log("Upgrade from " + version + " passed, including demo restore and account switch")
}
