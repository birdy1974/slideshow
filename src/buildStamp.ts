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
