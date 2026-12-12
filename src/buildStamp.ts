/** When the bundle the browser is running was built, or 'unbuilt' when the define is missing.
 *
 *  This exists because of a failure this repository has hit more than once: a change is merged, the
 *  tests pass, and the person looking at the screen still sees the old thing — because `index.html`
 *  points at hashed assets from an earlier `dist/`, or a container is serving the bundle that was
 *  copied into the image, or a popup has been open across a deploy and keeps painting the modules it
 *  loaded on the way in. Every one of those is argued about for an hour; a stamp in the footer settles
 *  it by looking.
 *
 *  Vite substitutes the token below at transform time (see the `build-stamp` plugin in
 *  vite.config.ts). It is declared globally in src/vite-env.d.ts and read through `typeof`, so a file
 *  compiled without the plugin — a Node driver, say — still loads instead of throwing.
 */
export const BUILD_STAMP: string = typeof __BUILD__ === 'string' ? __BUILD__ : 'unbuilt'

/** Which commit the backend reports, once `/api/health` has answered. An empty string means the
 *  health check has not landed yet (or there is no backend, as in a static preview).
 *
 *  This is not a second way of answering the same question — the container already bakes
 *  `SLIDESHOW_REVISION` in and `/api/health` already returns it (see `config.revision` and the
 *  `revision` key in main.py). It was simply never shown anywhere, so the only person who could
 *  answer 'which commit am I running' was someone with a terminal. */
let revision = ''
const listeners = new Set<() => void>()

export function noteBuildRevision(value: unknown): void {
  const next = typeof value === 'string' ? value.trim().slice(0, 12) : ''
  if (next === revision) return
  revision = next
  for (const notify of listeners) notify()
}

export function readBuildRevision(): string { return revision }

export function subscribeBuildRevision(notify: () => void): () => void {
  listeners.add(notify)
  return () => { listeners.delete(notify) }
}
