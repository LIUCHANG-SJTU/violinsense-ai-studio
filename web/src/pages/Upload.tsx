import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useI18n } from '../i18n'
import { Icon } from '../components/Icon'

export function Upload() {
  const { t } = useI18n()
  const u = t.upload
  const navigate = useNavigate()
  const inputRef = useRef<HTMLInputElement>(null)

  const [file, setFile] = useState<File | null>(null)
  const [dragging, setDragging] = useState(false)

  function pick(files: FileList | null) {
    if (files && files[0]) setFile(files[0])
  }

  const sizeLabel = file
    ? `${(file.size / (1024 * 1024)).toFixed(1)} MB`
    : u.fileSize.replace(/ •.*/, '')

  return (
    <>
      {/* Contextual toolbar (the global TopNav already sits above this) */}
      <div className="mx-auto flex w-full max-w-page items-center justify-between px-4 py-6 md:px-8">
        <button
          type="button"
          onClick={() => navigate('/')}
          className="group flex items-center gap-2 text-on-surface-variant transition-colors hover:text-pitch-curve"
        >
          <Icon name="arrow_back" size={20} className="transition-transform group-hover:-translate-x-1" />
          <span className="font-label-sm text-label-sm uppercase tracking-wider">{u.cancel}</span>
        </button>
        <div className="font-label-sm text-label-sm flex items-center gap-2 rounded-full border border-white/10 bg-surface-container-high px-3 py-1 text-silver-meta">
          <Icon name="lock" size={14} />
          {u.session}
        </div>
      </div>

      <div className="relative flex flex-1 items-center justify-center px-4 py-6 md:px-8">
        {/* Ambient glow */}
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-30">
          <div className="h-[500px] w-[500px] rounded-full bg-pitch-curve opacity-10 mix-blend-screen blur-[120px]" />
        </div>

        <div className="relative z-10 grid w-full max-w-4xl grid-cols-1 gap-4 md:grid-cols-12">
          {/* Upload area */}
          <div className="flex flex-col gap-4 md:col-span-8">
            <div
              onClick={() => inputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragging(false)
                pick(e.dataTransfer.files)
              }}
              className={`flex min-h-[400px] cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-8 transition-all ${
                file
                  ? 'border-solid border-pitch-curve/30'
                  : dragging
                    ? 'border-pitch-curve bg-pitch-curve/5'
                    : 'border-outline-variant hover:border-pitch-curve/50'
              }`}
            >
              <input
                ref={inputRef}
                type="file"
                accept=".wav,.mp3,.m4a,audio/*"
                className="hidden"
                onChange={(e) => pick(e.target.files)}
              />

              {!file ? (
                <div className="flex flex-col items-center space-y-6 text-center">
                  <div className="flex h-20 w-20 items-center justify-center rounded-full bg-surface-container-high transition-colors group-hover:bg-pitch-curve/10">
                    <Icon name="audio_file" size={40} className="text-pitch-curve" />
                  </div>
                  <div>
                    <h2 className="font-headline-md text-headline-md mb-2 text-on-surface">{u.title}</h2>
                    <p className="font-body-md text-body-md max-w-md mx-auto text-on-surface-variant">
                      {u.body}
                    </p>
                    <p className="font-data-mono mt-2 text-[11px] text-silver-meta">{u.formatsNote}</p>
                  </div>
                  <button
                    type="button"
                    className="font-label-sm text-label-sm flex items-center gap-2 rounded-full border border-outline-variant px-6 py-3 text-on-surface transition-all hover:border-pitch-curve hover:text-pitch-curve"
                  >
                    <Icon name="folder_open" size={18} />
                    {u.browse}
                  </button>
                </div>
              ) : (
                <div className="flex w-full flex-col items-center space-y-6 text-center">
                  <div className="relative flex h-20 w-20 items-center justify-center rounded-full border border-pitch-curve/50 bg-pitch-curve/20">
                    <Icon name="check_circle" size={40} className="text-pitch-curve" fill />
                  </div>
                  <h2 className="font-headline-md text-headline-md text-on-surface">{u.successTitle}</h2>
                  <div className="flex w-full max-w-md items-center justify-between rounded-lg border border-white/5 bg-surface-container-low p-4 text-left">
                    <div className="flex min-w-0 items-center gap-4">
                      <Icon name="graphic_eq" className="shrink-0 text-pitch-curve" />
                      <div className="min-w-0">
                        <p className="truncate font-data-mono text-data-mono text-on-surface">
                          {file.name}
                        </p>
                        <p className="font-label-sm text-label-sm mt-1 text-silver-meta">{sizeLabel}</p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        setFile(null)
                      }}
                      title={u.remove}
                      className="p-2 text-on-surface-variant transition-colors hover:text-error-red"
                    >
                      <Icon name="close" size={20} />
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Privacy / V0 banner */}
            <div className="flex items-start gap-3 rounded-lg border border-white/5 bg-surface-container-high/50 p-4">
              <Icon name="verified_user" className="mt-0.5 text-[20px] text-silver-meta" />
              <div>
                <h4 className="font-label-sm text-label-sm mb-1 uppercase tracking-wider text-on-surface">
                  {u.privacyTitle}
                </h4>
                <p className="font-body-md text-body-md text-sm text-silver-meta">{u.privacyBody}</p>
                <Link
                  to="/gallery"
                  className="font-label-sm text-label-sm mt-2 inline-flex items-center gap-1 text-pitch-curve hover:underline"
                >
                  {u.orBrowseGallery}
                  <Icon name="arrow_forward" size={14} />
                </Link>
              </div>
            </div>
          </div>

          {/* Config sidebar */}
          <div className="md:col-span-4">
            <div className="glass-panel flex h-full flex-col rounded-xl p-6">
              <h3 className="font-headline-md text-headline-md mb-6 border-b border-white/10 pb-4 text-on-surface">
                {u.paramsTitle}
              </h3>

              <div className="flex-grow space-y-6">
                <div className="space-y-2">
                  <label className="font-label-sm text-label-sm flex items-center gap-2 text-on-surface-variant">
                    <Icon name="music_note" size={16} />
                    {u.targetNote}
                  </label>
                  <select className="w-full rounded-lg border border-outline-variant bg-surface-container-low p-3 font-data-mono text-data-mono text-on-surface focus:border-pitch-curve focus:outline-none">
                    <option value="auto">{u.autoDetect}</option>
                    <option value="G3">G3 (Open G)</option>
                    <option value="D4">D4 (Open D)</option>
                    <option value="A4">A4 (Open A)</option>
                    <option value="E5">E5 (Open E)</option>
                  </select>
                  <p className="text-xs text-silver-meta">{u.targetNoteHelp}</p>
                </div>

                <div className="space-y-2">
                  <label className="font-label-sm text-label-sm flex items-center gap-2 text-on-surface-variant">
                    <Icon name="tune" size={16} />
                    {u.tuning}
                  </label>
                  <select className="w-full rounded-lg border border-outline-variant bg-surface-container-low p-3 font-data-mono text-data-mono text-on-surface focus:border-pitch-curve focus:outline-none">
                    <option>A = 440 Hz (Standard)</option>
                    <option>A = 442 Hz (European Symphonic)</option>
                    <option>A = 432 Hz (Verdi Tuning)</option>
                    <option>A = 415 Hz (Baroque)</option>
                  </select>
                </div>

                <div className="space-y-4 border-t border-white/5 pt-4">
                  {[
                    { label: u.isolateTimbre, on: true },
                    { label: u.generateSpectrogram, on: true },
                  ].map((tg) => (
                    <label key={tg.label} className="flex cursor-pointer items-center justify-between">
                      <span className="font-label-sm text-label-sm text-on-surface-variant">{tg.label}</span>
                      <span className="relative inline-flex items-center">
                        <input type="checkbox" defaultChecked={tg.on} className="peer sr-only" />
                        <span className="h-5 w-9 rounded-full bg-surface-container-highest peer-checked:bg-pitch-curve peer-focus:outline-none" />
                        <span className="absolute left-[2px] top-[2px] h-4 w-4 rounded-full border border-gray-300 bg-white transition-all peer-checked:translate-x-4" />
                      </span>
                    </label>
                  ))}
                </div>
              </div>

              <div className="mt-8 border-t border-white/10 pt-6">
                <button
                  type="button"
                  disabled={!file}
                  title={file ? u.startBtn : u.startBtnHint}
                  className={`font-data-mono text-data-mono flex w-full items-center justify-center gap-2 rounded-lg py-4 font-bold uppercase tracking-wider transition-all ${
                    file
                      ? 'cursor-pointer bg-pitch-curve text-on-primary hover:shadow-[0_0_15px_rgba(0,212,255,0.3)]'
                      : 'cursor-not-allowed bg-surface-container-highest text-on-surface-variant opacity-60'
                  }`}
                >
                  <Icon name="science" size={20} />
                  {u.startBtn}
                </button>
                <p className="font-data-mono mt-2 text-center text-[10px] text-silver-meta">
                  {file ? u.privacyTitle : u.startBtnHint}
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </>
  )
}
