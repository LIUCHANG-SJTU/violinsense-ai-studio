// 诊断 3: 结构正确的最小 SIMD 模块(v128.const+drop)能否通过 validate。
// Diagnostic 3: a structurally-correct minimal v128 module for the SIMD probe.
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const EXEC = process.env.CHROMIUM_PATH
const browser = await chromium.launch({
  executablePath: EXEC,
  args: ['--no-sandbox', '--use-gl=swiftshader', '--enable-unsafe-swiftshader'],
})
const page = await browser.newPage()
await page.goto('about:blank')
const out = await page.evaluate(() => {
  // 构造: header + type(v128 返回) + func + code(v128.const 16B immediate, 栈留 1 元素)
  const v128const = [0xfd, 0x0c]
  const codeBody = [0, ...v128const, ...Array(16).fill(0), 0x0b] // locals=0, const, end(栈顶 v128)
  const module = [
    0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00, // wasm header
    0x01, 0x05, 0x01, 0x60, 0x00, 0x01, 0x7b,       // type: () -> v128 (body 5 字节)
    0x03, 0x02, 0x01, 0x00,                          // func: type 0
    0x0a, codeBody.length + 2, 0x01, codeBody.length, ...codeBody,
  ]
  let simdOk = false, err = ''
  try { simdOk = WebAssembly.validate(new Uint8Array(module)) }
  catch (e) { err = String(e).slice(0, 160) }
  let simdCompileErr = ''
  try { new WebAssembly.Module(new Uint8Array(module)) } catch (e) { simdCompileErr = String(e).slice(0, 160) }
  // 对照: 把 v128 换成 i32(0x7f)+i32.const — 无 SIMD 模块必须也 validate(健全性)
  const plain = [
    0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00,
    0x01, 0x04, 0x01, 0x60, 0x00, 0x01, 0x7f,
    0x03, 0x02, 0x01, 0x00,
    0x0a, 0x06, 0x01, 0x04, 0x00, 0x41, 0x00, 0x0b,
  ]
  const plainOk = WebAssembly.validate(new Uint8Array(plain))
  return { ua: navigator.userAgent, simdOk, err, simdCompileErr, plainOk, nBytes: module.length }
})
console.log('DIAG3', JSON.stringify(out))
await browser.close()
