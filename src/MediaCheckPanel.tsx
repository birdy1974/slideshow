// A8 — the pre-flight popup: what is missing, and where the file probably went.
//
// The whole point is to ask this question *before* FFmpeg starts. FotoMagico's relink works because
// a remounted volume has not altered its files, so the candidates come back from the backend ranked
// by name + size + mtime and marked `same` when all three agree. The popup never asks the person to
// type a path: one click writes the candidate into the one reference it came from (src/mediaCheck.ts)
// and the project is then re-checked, because a relink that did not land is worse than none.
import { AlertTriangle, Check, Loader2, RefreshCw, Unlink, X } from 'lucide-react'
import { PopupBackdrop } from './layers'
import { useModalScrollLock } from './ui'
import { formatBytes, formatWhen, unmountedRoots, type MediaCandidate, type MediaEntry, type MediaReport } from './mediaCheck'

function Candidate({ candidate, onPick }: { candidate: MediaCandidate, onPick: () => void }) {
  return <button type="button" className={`media-candidate${candidate.same ? ' same' : ''}`} onClick={onPick}
    title={candidate.same ? 'Same name, same size, same modification time — this is the file'
      : 'Same name, but the size or time does not match what the project remembered'}>
    <span className="media-candidate-path">{candidate.path}</span>
    <span className="media-candidate-meta">
      {candidate.same && <em><Check size={11} /> the same file</em>}
      {formatBytes(candidate.size)} · {formatWhen(candidate.modified)}
    </span>
  </button>
}

function Entry({ entry, onRelink }: { entry: MediaEntry, onRelink: (candidate: MediaCandidate) => void }) {
  return <li className="media-entry">
    <div className="media-entry-head">
      <Unlink size={14} />
      <strong>{entry.photo ? `${entry.item} · ${entry.photo}` : entry.item}</strong>
      <span>{entry.slide ? `slide ${entry.slide}` : 'soundtrack'} · {entry.kind}</span>
    </div>
    <code className="media-entry-path">{entry.path}</code>
    <p className="media-entry-reason">{entry.reason}</p>
    {entry.candidates.length
      ? <div className="media-candidates">{entry.candidates.map(c => <Candidate key={c.path} candidate={c} onPick={() => onRelink(c)} />)}</div>
      : <p className="media-entry-none">No other file with that name was found on the mounted volumes — pick the picture again from the media browser.</p>}
  </li>
}

export function MediaCheckPanel({ report, busy, onRelink, onRecheck, onClose }: {
  report: MediaReport | null
  busy: boolean
  onRelink: (entry: MediaEntry, candidate: MediaCandidate) => void
  onRecheck: () => void
  onClose: () => void
}) {
  useModalScrollLock(true)
  const broken = report ? report.entries.filter(e => !e.ok) : []
  const gone = unmountedRoots(report)
  return <PopupBackdrop className="media-check-backdrop" onDismiss={onClose} role="dialog" ariaLabel="Media check">
    <div className="media-check">
      <header>
        <div><h2>Media check</h2><p>{report
          ? `${report.checked} file${report.checked === 1 ? '' : 's'} in this project · ${report.missing} missing`
          : 'Asking the backend what it can still find…'}</p></div>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Close"><X size={16} /></button>
      </header>
      {!report && !busy && <div className="notice amber">The check needs the backend.</div>}
      {busy && <div className="media-check-busy"><Loader2 size={14} className="spin" /> Checking every photo, movie and track…</div>}
      {report && report.missing === 0 && !busy && <div className="notice"><Check size={14} /> Every file the project names is where it says it is.</div>}
      {gone.length > 0 && <div className="notice amber">
        <AlertTriangle size={14} />
        <span>{gone.join(', ')} {gone.length === 1 ? 'is' : 'are'} not mounted right now. Plug the volume back in
          before relinking anything — the files are probably still exactly where they were.</span>
      </div>}
      {report?.truncated && <div className="notice amber">The library is large and the search stopped early, so this
        list of places to look is not complete.</div>}
      {broken.length > 0 && <ul className="media-entries">
        {broken.map(entry => <Entry key={`${entry.slide}-${entry.photo}-${entry.path}`} entry={entry}
          onRelink={candidate => onRelink(entry, candidate)} />)}
      </ul>}
      <footer>
        {/* the only place the spinner is seen: a project is edited, and the person decides the
            storyline is settled enough to ask the backend again */}
        <button type="button" className="btn soft" onClick={() => onRecheck()} disabled={busy}>
          {busy ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} Check again
        </button>
        <span>{report ? (report.missing > 0
          ? `${report.recoverable} of ${report.missing} can be relinked · looked at ${report.searched} library entries`
          : 'Nothing missing · nothing had to be searched') : ''}</span>
        <button type="button" className="btn" onClick={onClose}>Done</button>
      </footer>
    </div>
  </PopupBackdrop>
}
