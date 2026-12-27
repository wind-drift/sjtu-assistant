// Run the web profile without other user plugins, model credentials or chat history.
import { runProfile } from './node_modules/@deepseek-ai/dsh/lib/profile-boot.js'
import { loadLayeredEnv } from '@deepseek-ai/dsh-app-boot'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import YAML from 'yaml'

const file = 'profiles/web/cordis.patch.yml'
const serverName = 'sjtu_community'
const timeout = () => AbortSignal.timeout(45000)

async function call(ctx, tool) {
  const name = 'mcp__' + serverName + '__' + tool
  const { results } = await ctx.get('tools').execute({
    calls: [{ type: 'tool-call', id: 'check-' + tool, name, arguments: '{}' }],
    signal: timeout(),
  })
  const { isError, value } = results[0].result
  if (isError) throw new Error('MCP call failed')
  return value.structuredContent ?? JSON.parse(value.content[0].text)
}

async function verify(ctx) {
  const manager = ctx.get('mcpManager')
  await manager.whenSettled(timeout())
  const { status } = manager.list().find(s => s.name === serverName) ?? {}
  console.log('SJTU status', status?.state ?? 'missing', 'tools', status?.toolCount ?? 0)
  if (status?.state !== 'connected' || status.toolCount !== 25) return false

  // The root menu is local. It needs neither campus login nor a model request.
  const menu = await call(ctx, 'canvas_browse')
  if (!menu.catalog_only || !menu.items?.length) return false
  console.log('SJTU local tool call OK')
  if (!process.argv.includes('--online')) return true

  const checks = {
    canvas_status: data => data.authenticated === true,
    jw_catalog: data => data.authorized === true,
    shuiyuan_whoami: data => data.ok === true,
    jcourse_status: data => data.status === 'authorized',
  }
  let passed = true
  for (const [tool, check] of Object.entries(checks)) {
    const ok = await call(ctx, tool).then(check).catch(() => false)
    console.log('SJTU', tool, ok ? 'OK' : 'NOT VERIFIED')
    if (!ok) passed = false
  }
  return passed
}

async function main() {
  const source = path.join(process.env.DSH_HOME, file)
  const rows = YAML.parse(fs.readFileSync(source, 'utf8'))
  const server = rows.find(row => row.id === 'mcp-manager')?.config?.servers?.[serverName]
  if (server?.transport !== 'stdio' || server.enabled === false) return false
  const temp = fs.mkdtempDisposableSync(path.join(os.tmpdir(), 'sjtu-dsh-'))
  let ctx
  try {
    const target = path.join(temp.path, file)
    fs.mkdirSync(path.dirname(target), { recursive: true })
    const config = { servers: { [serverName]: server } }
    fs.writeFileSync(target, YAML.stringify([{ id: 'mcp-manager', config }]))
    process.env.DSH_HOME = temp.path
    process.env.DSH_TELEMETRY_DISABLED = '1'
    const app = await runProfile({
      environment: loadLayeredEnv('dsh'), profile: 'web', patchFiles: [],
      args: ['--host', '127.0.0.1', '--port', '0', '--no-open'],
    })
    ctx = app.ctx
    return await verify(ctx)
  } finally {
    try { await ctx?.fiber.dispose() } finally { temp.remove() }
  }
}

// Do not print raw MCP results, user settings, or signed Web URLs.
const ok = await main().catch(() => false)
if (!ok) console.log('SJTU check failed. Check the installation, MCP settings or site logins.')
process.exit(ok ? 0 : 1)
