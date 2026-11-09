#!/usr/bin/env node
// Write an org's own copy of the Project State pages (decision 2026-10-01-surfaces-directory-and-console-front-door,
// item 2): the Console plus its single pages, ready to publish into the admin's own claude.ai account.
//
// The plugin ships one page, console.html, and manifest.json, both built by artifacts/project-state-views/build.mjs.
// Every single page is the Console with three lines changed (title, description, boot line), so they are made here
// rather than shipped 18 times. build.mjs checks that this output equals its own dist/, byte for byte.
//
//   node make.mjs <outdir> [--connector-url <url>]
//       writes <outdir>/<file> for every manifest entry and prints the publish list as JSON
//
// --connector-url is the publishing org's own server, as its whoami reports it (surfaces.connector.url, e.g.
// https://agentiiv.project-state.app/mcp). The page names it when a viewer has not added the connector yet; without
// it the page names cloud.project-state.app, which is wrong for a customer-run server. It changes only the
// PS.CONNECTOR_URL line, not PS.BUILD, so the server still sees the page as its own build.

import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const CONNECTOR_LINE = /^PS\.CONNECTOR_URL = '[^']*'$/

// A connector address a page may name: https, a host, the /mcp path, nothing else (no query, no credentials).
export function checkConnectorUrl(url) {
  let u
  try { u = new URL(url) } catch { throw new Error(`--connector-url "${url}" is not a URL`) }
  if (u.protocol !== 'https:' || u.username || u.password || u.search || u.hash || u.pathname !== '/mcp') {
    throw new Error(`--connector-url "${url}" must be https://<host>/mcp, as whoami's surfaces.connector.url gives it`)
  }
  return u.origin + '/mcp'
}

// One page from the Console: its <title>, its <meta name="description"> and its PS.boot line, and, for another
// server's org, its PS.CONNECTOR_URL line.
export function pageHtml(consoleHtml, entry, { connectorUrl } = {}) {
  const lines = consoleHtml.split('\n')
  if (!lines[0].startsWith('<title>') || !lines[1].startsWith('<meta name="description"')) throw new Error('console.html does not start with its title and description')
  const boot = lines.findIndex((l) => l.startsWith('PS.boot('))
  if (boot < 0) throw new Error('console.html has no PS.boot line')
  lines[0] = `<title>${entry.title}</title>`
  lines[1] = `<meta name="description" content="${entry.description.replace(/"/g, '&quot;')}">`
  lines[boot] = `PS.boot({ viewIds: ${JSON.stringify(entry.views)}, single: ${entry.views.length === 1}, title: ${JSON.stringify(entry.title)} })`
  if (connectorUrl) {
    const at = lines.findIndex((l) => CONNECTOR_LINE.test(l))
    if (at < 0) throw new Error('console.html has no PS.CONNECTOR_URL line')
    lines[at] = `PS.CONNECTOR_URL = '${checkConnectorUrl(connectorUrl)}'`
  }
  return lines.join('\n')
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
if (isMain) {
  const here = path.dirname(fileURLToPath(import.meta.url))
  const args = process.argv.slice(2)
  const flag = args.indexOf('--connector-url')
  const connectorUrl = flag >= 0 ? args.splice(flag, 2)[1] : undefined
  const out = args[0]
  if (!out || args.length !== 1 || (flag >= 0 && !connectorUrl)) { console.error('usage: node make.mjs <outdir> [--connector-url https://<host>/mcp]'); process.exit(2) }
  try { if (connectorUrl) checkConnectorUrl(connectorUrl) } catch (err) { console.error(err.message); process.exit(2) }
  const consoleHtml = fs.readFileSync(path.join(here, 'console.html'), 'utf8')
  const manifest = JSON.parse(fs.readFileSync(path.join(here, 'manifest.json'), 'utf8'))
  fs.mkdirSync(out, { recursive: true })
  const list = manifest.map((e) => {
    const file = path.resolve(out, e.file)
    fs.writeFileSync(file, pageHtml(consoleHtml, e, { connectorUrl }))
    return { key: e.key, file, title: e.title, description: e.description, tools: e.tools }
  })
  console.log(JSON.stringify(list, null, 2))
}
