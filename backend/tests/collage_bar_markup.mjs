// Render CollageTimingBars to static markup in Node, and answer the questions that only a
// rendered tree can answer: which element a boundary line is a *child* of, and what percentage
// it is drawn at. Those two facts are the whole difference between "the line sits on the edge
// of the bar" and "the line sits somewhere inside it, so the pointer you land on is the track".
// No browser is involved: `react-dom/server` gives the markup, and a tag scanner gives parents.
//
// Usage: node collage_bar_markup.mjs [repo-root]   → one JSON object on stdout
import { readFileSync, writeFileSync, mkdirSync, existsSync, rmSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// default to the repo root, two levels above this file, so the driver answers the same
// question wherever the suite happens to be running from
const ROOT = path.resolve(process.argv[2] || fileURLToPath(new URL('../..', import.meta.url)))
// Under `node_modules/.cache`, not `/tmp`: the emitted files import `react` and
// `react/jsx-runtime` by bare name, and Node resolves those by walking up from the *file*.
const OUT = path.join(ROOT, 'node_modules/.cache/collage-bar-markup')
// Needs the dev toolchain: a compiler to turn TSX into JS, and a renderer to turn the
// component into markup. A production image ships only `react`/`react-dom` in `dependencies`,
// so say so and step aside rather than failing a suite that cannot compile anything.
const MISSING = ['node_modules/typescript/lib/tsc.js', 'node_modules/react-dom/server.node.js', 'node_modules/@types/react/index.d.ts']
  .filter(rel => !existsSync(path.join(ROOT, rel)))
if (MISSING.length) {
  console.log(JSON.stringify({ skipped: `the markup harness needs ${MISSING.join(', ')}` }))
  process.exit(0)
}
mkdirSync(OUT, { recursive: true })
rmSync(OUT, { recursive: true, force: true })
mkdirSync(OUT, { recursive: true })

// The three-file closure the component needs. `tsc` is run as a compiler, not a type-checker:
// type errors do not stop emit, and the point of this driver is the emitted tree.
const SOURCES = ['src/CollageTimingBars.tsx', 'src/collageCore.ts', 'src/CollageLaneMath.ts']
execFileSync(process.execPath, [
  path.join(ROOT, 'node_modules/typescript/lib/tsc.js'),
  '--ignoreConfig', '--target', 'es2022', '--module', 'esnext', '--moduleResolution', 'bundler', '--jsx', 'react-jsx',
  '--skipLibCheck', '--outDir', OUT, ...SOURCES.map(rel => path.join(ROOT, rel)),
], { stdio: ['ignore', 'ignore', 'pipe'] })
// `--outDir` mirrors the sources' common root, which is the repo root: the files land in
// `OUT/src/…` with their original extensions swapped for `.js`.
const EMIT = SOURCES.map(rel => path.join(OUT, rel).replace(/\.tsx?$/, '.js'))

// Node wants real extensions on the relative specifiers tsc left bare.
for (const file of EMIT) {
  const js = readFileSync(file, 'utf8').replace(/from '(\.\/[A-Za-z0-9_-]+)'/g, "from '$1.mjs'")
  writeFileSync(file.replace(/\.js$/, '.mjs'), js)
}

const { CollageTimingBars } = await import(EMIT[0].replace(/\.js$/, '.mjs'))
const core = await import(path.join(OUT, 'src/collageCore.mjs'))
const lane = await import(path.join(OUT, 'src/CollageLaneMath.mjs'))
const React = (await import('react')).default
const { renderToStaticMarkup } = await import('react-dom/server')

// Two photos, both frozen, with a window that is nowhere near the left edge: `start`/`gone`
// have to land on the block's two edges, `land`/`leave` between them, and every one of them at
// the same x as the time it claims. A spec that starts at 0 would hide the first bug outright.
const SPEC = {
  photos: [
    { path: 'photos/a.jpg', at: 0.400, land: 1.100, leave: 3.200, until: 4.000, entrance: 'fade', exit: 'fade' },
    { path: 'photos/b.jpg', at: 4.200, land: 4.900, leave: 6.400, until: 7.500, entrance: 'slide-left', exit: 'zoom-out' },
  ],
  layout: { type: 'grid-2' },
}
const DURATION = 8.4
const TAIL = 0.5
// The rows are laid out across the whole slide, outgoing join included — that is the
// denominator every percentage here is measured against.
const SPAN = DURATION + TAIL

const html = renderToStaticMarkup(React.createElement(CollageTimingBars, {
  spec: SPEC, duration: DURATION, selected: [0], onSelected: () => {}, onChange: () => {},
  fps: 30, playhead: 2.5, tail: TAIL, order: [0, 1],
}))

/** A small tag scanner: enough to know each element's parent chain and its inline `left`,
 *  which is the entire question. Void elements and self-closing tags do not open a frame. */
const VOID = new Set(['br', 'img', 'input', 'hr', 'source'])
function tree(markup) {
  const root = { tag: '#root', attrs: {}, children: [], parent: null }
  let node = root
  const re = /<(\/?)([a-zA-Z][a-zA-Z0-9-]*)((?:"[^"]*"|'[^']*'|[^>"])*)>/g
  let m
  while ((m = re.exec(markup))) {
    const [, close, rawTag, rawAttrs] = m
    const tag = rawTag.toLowerCase()
    if (close) { node = node.parent || root; continue }
    const attrs = {}
    const ar = /([a-zA-Z-]+)="([^"]*)"/g
    let am
    while ((am = ar.exec(rawAttrs))) attrs[am[1]] = am[2]
    const el = { tag, attrs, children: [], parent: node }
    node.children.push(el)
    if (!VOID.has(tag) && !rawAttrs.trimEnd().endsWith('/')) node = el
  }
  return root
}
const cls = n => (n.attrs.class || '').split(/\s+/).filter(Boolean)
function walk(n, out = []) { for (const c of n.children) { out.push(c); walk(c, out) } return out }
const nodes = walk(tree(html))
const leftOf = n => { const m = (n.attrs.style || '').match(/left:\s*([-0-9.]+)%/); return m ? Number(m[1]) : null }
const widthOf = n => { const m = (n.attrs.style || '').match(/width:\s*([-0-9.]+)%/); return m ? Number(m[1]) : null }

/** Every track, and inside it the bar and the four lines, flattened into the percentages a browser
 *  actually paints. A percentage `left` resolves against the element's own containing block, so a
 *  line nested in the bar is measured in *bar* space and a line in the track is measured in
 *  *timeline* space — which is the whole difference between a handle you can grab and one you can't.
 *  `expected` is the same time turned into a timeline percentage by arithmetic the test can do for
 *  itself, so the assertion is against the authored numbers, not against this file's own reading. */
const tracks = nodes.filter(n => cls(n).includes('collage-bar-track'))
let photo = -1
const rows = tracks.map(track => {
  if (track.children.some(n => cls(n).includes('collage-bar-block'))) photo += 1
  const block = track.children.find(n => cls(n).includes('collage-bar-block')) || null
  const inTrack = track.children.filter(n => cls(n).includes('collage-bar-line'))
  const inBlock = block ? block.children.filter(n => cls(n).includes('collage-bar-line')) : []
  const blockLeft = block ? leftOf(block) ?? 0 : 0
  const blockWidth = block ? widthOf(block) ?? 0 : 0
  return {
    block: block ? { left: leftOf(block), width: widthOf(block) } : null,
    // Where the bar itself sits in timeline space, so a line's `at` can be compared with it.
    barRight: block ? blockLeft + (blockWidth ?? 0) : null,
    // The window the bar is drawn from, in the component's own arithmetic — start, then each next
    // boundary kept at least MIN_WINDOW past the previous one. Written here, and not read out of the
    // markup, so a handle painted somewhere else is a difference this file can see.
    expected: block ? (() => {
      const win = core.photoEdges(SPEC, photo, 0)
      const start = Math.max(0, win.start)
      const land = Math.max(start + lane.MIN_WINDOW, win.land)
      const leave = Math.max(land, win.leave)
      const gone = Math.max(leave + lane.MIN_WINDOW, win.gone)
      return { start, land, leave, gone }
    })() : null,
    trackChildren: track.children.map(n => cls(n).join('.') || n.tag),
    lines: [...inTrack, ...inBlock].map(n => {
      const own = leftOf(n) ?? 0
      const parent = inTrack.includes(n) ? 'track' : 'block'
      return {
        edge: cls(n).find(c => c !== 'collage-bar-line'),
        parent,
        left: own,
        // timeline percentage the browser ends up painting
        at: parent === 'track' ? own : blockLeft + (blockWidth * own) / 100,
      }
    }),
    playhead: track.children.filter(n => cls(n).includes('collage-bar-playhead')).length,
  }
})

const has = sel => (html.match(new RegExp(sel, 'g')) || []).length
console.log(JSON.stringify({
  rows,
  counts: {
    tracks: tracks.length, lines: nodes.filter(n => cls(n).includes('collage-bar-line')).length,
    blocks: nodes.filter(n => cls(n).includes('collage-bar-block')).length,
    zones: has('collage-bar-zone'), handles: has('collage-bar-handle'), ghosts: has('collage-bar-ghost'),
    playheads: has('collage-bar-playhead'),
  },
  // What a boundary is rendered as. Event handlers do not survive static markup, so this can
  // only answer the tag question — that each line is a focusable <button>, which is what makes
  // it grabbable at all and what a stray <div> would quietly take away.
  lineTags: [...new Set(nodes.filter(n => cls(n).includes('collage-bar-line')).map(n => n.tag))],
  duration: DURATION, tail: TAIL, span: SPAN,
  // how the driver knows which photo each row is the bar of, so a fence can notice a row that
  // stopped rendering a bar at all instead of quietly comparing against nothing
  photos: SPEC.photos.length,
  // The authored times the driver above asked for, so the test can compare a painted
  // percentage with a number it computed itself rather than with one this file measured.
  authored: SPEC.photos.map(ph => ({ start: ph.at, land: ph.land, leave: ph.leave, gone: ph.until })),
}, null, 1))
