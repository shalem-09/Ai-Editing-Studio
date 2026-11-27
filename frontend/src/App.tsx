import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Archive,
  Download,
  FolderOpen,
  HardDrive,
  Image,
  LayoutDashboard,
  Library,
  Settings,
  Sparkles,
  Video,
  WandSparkles,
  Music,
  Trash2,
  Plus,
  Search,
  Bell,
  X,
} from 'lucide-react'
import './App.css'

type StorageMode = 'space' | 'balanced' | 'quality'
type StorageCategory = { name: string; size: number; detail: string }
type StorageLocations = { models: string; cache: string }

const API = 'http://127.0.0.1:8000'

const navItems = [
  { label: 'Dashboard', icon: LayoutDashboard },
  { label: 'Kids Studio', icon: Sparkles },
  { label: 'Gaming Studio', icon: Video },
  { label: 'Image Studio', icon: Image },
  { label: 'Text to Video', icon: Sparkles },
  { label: 'Thumbnail Generator', icon: Image },
  { label: 'Video Editor', icon: WandSparkles },
  { label: 'Voice Studio', icon: Music },
  { label: 'Music Studio', icon: Music },
  { label: 'Sound Effects', icon: Music },
  { label: 'Character Library', icon: Library },
  { label: 'Downloads', icon: Download },
  { label: 'YouTube Tools', icon: Video },
  { label: 'Storage', icon: HardDrive },
]

function bytesLabel(bytes: number) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  return `${(bytes / 1024 ** index).toFixed(index > 1 ? 1 : 0)} ${units[index]}`
}

async function responseError(response: Response, fallback: string) {
  try {
    const result = await response.json()
    return typeof result.detail === 'string' ? result.detail : fallback
  } catch {
    return fallback
  }
}

function App() {
  const [active, setActive] = useState('Dashboard')
  const [storageMode, setStorageMode] = useState<StorageMode>('space')
  const [categories, setCategories] = useState<StorageCategory[]>([])
  const [locations, setLocations] = useState<StorageLocations>({ models: '', cache: '' })
  const [total, setTotal] = useState(0)
  const [free, setFree] = useState(0)
  const [showToast, setShowToast] = useState(false)
  const [backendError, setBackendError] = useState('')
  const [projectSearch, setProjectSearch] = useState('')
  const [projects, setProjects] = useState<Array<{ id: number; name: string; channel: string }>>([])
  const [media, setMedia] = useState<Array<{ id: number; name: string; kind: string; size: number }>>([])

  useEffect(() => {
    const controller = new AbortController()
    async function loadWorkspace() {
      try {
        const responses = await Promise.all([
          fetch(`${API}/api/health`, { signal: controller.signal }),
          fetch(`${API}/api/storage`, { signal: controller.signal }),
          fetch(`${API}/api/projects`, { signal: controller.signal }),
          fetch(`${API}/api/media`, { signal: controller.signal }),
        ])
        if (responses.some(response => !response.ok)) throw new Error('The local API returned an error while loading workspace data.')
        const [health, storage, projectList, mediaList] = await Promise.all(responses.map(response => response.json()))
        if (!health.ok) throw new Error('The local API health check failed.')
        setCategories(storage.categories)
        setTotal(storage.total)
        setFree(storage.free)
        setStorageMode(storage.mode)
        setLocations({ models: storage.locations.models, cache: storage.locations.cache })
        setProjects(projectList)
        setMedia(mediaList)
        setBackendError('')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setBackendError(error instanceof Error ? error.message : 'Cannot connect to the local backend.')
      }
    }
    void loadWorkspace()
    return () => controller.abort()
  }, [])

  const usedPercent = useMemo(() => total > 0 ? Math.min(100, (total / (total + free)) * 100) : 0, [total, free])
  const visibleProjects = projects.filter(project => `${project.name} ${project.channel}`.toLowerCase().includes(projectSearch.toLowerCase())).slice(0, 5)

  async function changeMode(mode: StorageMode) {
    setStorageMode(mode)
    await fetch(`${API}/api/settings/storage-mode`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    })
  }

  async function changeStorageLocations(models: string, cache: string) {
    const response = await fetch(`${API}/api/settings/storage-locations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ models, cache }),
    })
    const data = await response.json()
    if (!response.ok) throw new Error(data.detail || 'Could not save storage locations')
    setLocations({ models: data.models, cache: data.cache })
  }

  async function createProject() {
    const response = await fetch(`${API}/api/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'Untitled Project', channel: 'Kids' }),
    })
    if (response.ok) setProjects(await response.json())
  }

  async function cleanupCache() {
    const response = await fetch(`${API}/api/storage/cleanup`, { method: 'POST' })
    if (!response.ok) return
    const data = await response.json()
    setShowToast(true)
    setCategories(data.categories)
    setTotal(data.total)
    setFree(data.free)
    setTimeout(() => setShowToast(false), 3000)
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><WandSparkles size={21} /></div>
          <div><strong>AI Creator</strong><span>Studio</span></div>
        </div>
        <nav>
          {navItems.map(item => (
            <button key={item.label} aria-label={item.label} className={active === item.label ? 'nav-item active' : 'nav-item'} onClick={() => setActive(item.label)}>
              <item.icon size={18} />
              <span>{item.label}</span>
              {item.label === 'Character Library' && <span className="nav-count">0</span>}
            </button>
          ))}
        </nav>
        <div className="storage-mini">
          <div className="storage-mini-head"><span>Local storage</span><strong>{bytesLabel(free)} free</strong></div>
          <div className="progress"><span style={{ width: `${usedPercent}%` }} /></div>
          <button onClick={() => setActive('Storage')}>Manage storage</button>
        </div>
      </aside>

      <main>
        <header className="topbar">
          <div className="search"><Search size={17} /><input aria-label="Search projects" value={projectSearch} onChange={event => setProjectSearch(event.target.value)} placeholder="Search recent projects" /></div>
          <div className="top-actions">
            <button className="icon-button" aria-label="Open downloads" onClick={() => setActive('Downloads')}><Bell size={18} /></button>
            <button className="avatar" aria-label="Open storage settings" onClick={() => setActive('Storage')}>AC</button>
          </div>
        </header>

        <div className="content">
          {backendError && <p className="api-banner" role="alert">Backend unavailable: {backendError} Start it with <code>.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000</code>.</p>}
          {active === 'Storage' ? (
            <StorageView key={`${locations.models}|${locations.cache}`} mode={storageMode} categories={categories} total={total} free={free} locations={locations} onMode={changeMode} onCleanup={cleanupCache} onSaveLocations={changeStorageLocations} />
          ) : active === 'Downloads' ? (
            <DownloadsView media={media} onRefresh={async () => {
              const response = await fetch(`${API}/api/media`)
              if (!response.ok) throw new Error(await responseError(response, 'Could not load downloads.'))
              setMedia(await response.json())
            }} />
          ) : active !== 'Dashboard' ? (
            <ToolWorkspace title={active} onMediaAdded={async () => setMedia(await (await fetch(`${API}/api/media`)).json())} />
          ) : (
            <>
              <div className="page-heading">
                <div><p className="eyebrow">WORKSPACE</p><h1>{active}</h1></div>
                <button className="primary" onClick={createProject}><Plus size={17} /> New project</button>
              </div>

              <section className="hero-card">
                <div className="hero-copy">
                  <span className="status-dot">LOCAL-FIRST</span>
                  <h2>Create without limits.<br />Keep everything yours.</h2>
                  <p>Your private content studio for kids animation and gaming videos.</p>
                  <button className="primary" onClick={createProject}><WandSparkles size={17} /> Start creating</button>
                </div>
                <div className="hero-visual">
                  <div className="orb orb-one" /><div className="orb orb-two" />
                  <div className="play-card"><div className="play-icon">▶</div><div><strong>New adventure</strong><span>1080p · 00:42</span></div></div>
                </div>
              </section>

              <div className="section-head"><div><p className="eyebrow">QUICK CREATE</p><h3>Choose a workflow</h3></div></div>
              <section className="feature-grid">
                {[
                  ['Kids Story', 'Turn an idea into an animated story', Sparkles, 'Kids Studio'],
                  ['Gaming Shorts', 'Find and clip the best moments', Video, 'Gaming Studio'],
                  ['Create Image', 'Make thumbnails and artwork', Image, 'Image Studio'],
                  ['Edit Video', 'Cut, caption and enhance footage', WandSparkles, 'Video Editor'],
                ].map(([title, description, Icon, destination]) => (
                  <button className="feature-card" key={title as string} onClick={() => setActive(destination as string)}>
                    <div className="feature-icon">{(() => { const C = Icon as typeof Sparkles; return <C size={21} /> })()}</div>
                    <div><h4>{title as string}</h4><p>{description as string}</p></div>
                    <span className="arrow">›</span>
                  </button>
                ))}
              </section>

              <div className="lower-grid">
                <section className="panel">
                  <div className="panel-head"><h3>Recent projects</h3><button className="text-button" onClick={async () => setProjects(await (await fetch(`${API}/api/projects`)).json())}>Refresh</button></div>
                  {visibleProjects.length === 0 ? (
                    <div className="empty-state"><FolderOpen size={28} /><strong>No projects yet</strong><span>Create your first project to get started</span></div>
                  ) : visibleProjects.map(project => (
                    <div className="project-row" key={project.id}><div className="project-thumb"><Video size={17} /></div><div><strong>{project.name}</strong><span>{project.channel} channel</span></div></div>
                  ))}
                </section>
                <section className="panel">
                  <div className="panel-head"><h3>Storage health</h3><button className="icon-button" onClick={() => setActive('Storage')}><Settings size={16} /></button></div>
                  <div className="storage-ring"><div style={{ '--percent': `${usedPercent}%` } as React.CSSProperties}><span>{bytesLabel(total)}</span><small>in use</small></div></div>
                  <div className="storage-actions"><button onClick={cleanupCache}><Trash2 size={16} /> Clean cache</button><button onClick={() => setActive('Storage')}>Manage</button></div>
                </section>
              </div>
            </>
          )}
        </div>
      </main>
      {showToast && <div className="toast"><Archive size={17} /> Cache cleanup completed</div>}
    </div>
  )
}

function ToolWorkspace({ title, onMediaAdded }: { title: string; onMediaAdded: () => void }) {
  const [uploading, setUploading] = useState(false)
  const [message, setMessage] = useState('')
  const [resolution, setResolution] = useState('1080p')
  const [aspect, setAspect] = useState('16:9')
  const [format, setFormat] = useState<'mp4' | 'mov' | 'webm'>('mp4')
  const [selectedId, setSelectedId] = useState('')
  const [selectedVideoIds, setSelectedVideoIds] = useState<string[]>([])
  const [selectedAudioIds, setSelectedAudioIds] = useState<string[]>([])
  const [trackOffsets, setTrackOffsets] = useState<Record<string, number>>({})
  const [trackVolumes, setTrackVolumes] = useState<Record<string, number>>({})
  const [trimStart, setTrimStart] = useState('00:00:00')
  const [trimEnd, setTrimEnd] = useState('')
  const [splitTime, setSplitTime] = useState('00:00:00')
  const [audioSpeed, setAudioSpeed] = useState(1)
  const [audioVolume, setAudioVolume] = useState(1)
  const [noiseReduction, setNoiseReduction] = useState(false)
  const [recording, setRecording] = useState(false)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const [processing, setProcessing] = useState(false)
  const [media, setMedia] = useState<Array<{ id: number; name: string; kind: string; size: number }>>([])
  const [characterName, setCharacterName] = useState('')
  const [characterDescription, setCharacterDescription] = useState('')
  const [characterImageId, setCharacterImageId] = useState('')
  const [story, setStory] = useState('')
  const [storyNarration, setStoryNarration] = useState(true)
  const [storyMusic, setStoryMusic] = useState(true)
  const [language, setLanguage] = useState('English')
  const [voice, setVoice] = useState('female')
  const [voiceText, setVoiceText] = useState('')
  const [voiceSpeed, setVoiceSpeed] = useState(1)
  const [voicePitch, setVoicePitch] = useState(0)
  const [voiceEcho, setVoiceEcho] = useState(false)
  const [musicStyle, setMusicStyle] = useState('Cinematic')
  const [musicDuration, setMusicDuration] = useState(10)
  const [musicVolume, setMusicVolume] = useState(0.35)
  const [videoSpeed, setVideoSpeed] = useState(1)
  const [editorPreset, setEditorPreset] = useState<'standard' | 'gta5-highlights' | 'wwe2k25-match'>('standard')
  const [overlayText, setOverlayText] = useState('')
  const [clipTransition, setClipTransition] = useState<'cut' | 'fade'>('cut')
  const [soundEffect, setSoundEffect] = useState('Whoosh')
  const [characters, setCharacters] = useState<Array<{ id: number; name: string; description: string }>>([])
  const [imageOperation, setImageOperation] = useState('enhance')
  const [aiImageMode, setAiImageMode] = useState<'text-to-image' | 'image-to-image'>('text-to-image')
  const [imagePrompt, setImagePrompt] = useState('')
  const [imageExportResolution, setImageExportResolution] = useState<'1080p' | '2160p'>('1080p')
  const [imageExportAspect, setImageExportAspect] = useState('16:9')
  const [latestGeneratedImageId, setLatestGeneratedImageId] = useState<number | null>(null)
  const [thumbnailCount, setThumbnailCount] = useState(3)
  const [motionDuration, setMotionDuration] = useState(4)
  const [youtubeTopic, setYoutubeTopic] = useState('')
  const [youtubeChannel, setYoutubeChannel] = useState('General')
  const [youtubeResult, setYoutubeResult] = useState('')

  useEffect(() => {
    fetch(`${API}/api/media`).then(r => r.json()).then(setMedia).catch(() => setMedia([]))
    fetch(`${API}/api/characters`).then(r => r.json()).then(setCharacters).catch(() => setCharacters([]))
  }, [])

  async function upload(fileList: FileList | null) {
    if (!fileList?.length) return
    setUploading(true)
    setMessage('')
    try {
      for (const file of Array.from(fileList)) {
        const extension = file.name.split('.').pop()?.toLowerCase() || ''
        const allowed = {
          video: ['mp4', 'mov', 'webm', 'mkv', 'avi', 'm4v', 'mpeg', 'mpg'],
          audio: ['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'opus'],
          image: ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif', 'tif', 'tiff'],
        }
        const kind = file.type.startsWith('video/') ? 'video' : file.type.startsWith('audio/') ? 'audio' : file.type.startsWith('image/') ? 'image' : ''
        const inferredKind = kind || Object.entries(allowed).find(([, extensions]) => extensions.includes(extension))?.[0]
        if (!inferredKind || !allowed[inferredKind as keyof typeof allowed].includes(extension)) {
          throw new Error(`Unsupported file type: ${file.name}`)
        }
        if (file.size > 20 * 1024 * 1024 * 1024) throw new Error(`${file.name} exceeds the 20 GiB upload limit.`)
        const form = new FormData()
        form.append('file', file)
        const response = await fetch(`${API}/api/media/upload?kind=${inferredKind}`, { method: 'POST', body: form })
        if (!response.ok) throw new Error(await responseError(response, 'Upload failed.'))
      }
      await onMediaAdded()
      setMedia(await (await fetch(`${API}/api/media`)).json())
      setMessage('Media uploaded successfully.')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Upload failed.')
    } finally {
      setUploading(false)
    }
  }

  async function renderTimelineAudio() {
    if (!selectedId || selectedAudioIds.length === 0) {
      setMessage('Choose a video and at least one audio timeline track.')
      return
    }
    setProcessing(true)
    setMessage(`Rendering ${selectedAudioIds.length} audio timeline tracks with the video…`)
    try {
      const response = await fetch(`${API}/api/video/timeline`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_id: Number(selectedId),
          tracks: selectedAudioIds.map(id => ({
            media_id: Number(id),
            start_offset: trackOffsets[id] ?? 0,
            volume: trackVolumes[id] ?? musicVolume,
            loop: true,
          })),
          format,
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Timeline audio render failed.')
      setMessage(`Timeline export ready: ${result.name} (${result.audio_tracks} audio tracks)`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Timeline audio render failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function suggestYouTubeText() {
    setProcessing(true)
    setMessage('Creating offline title and description ideas...')
    try {
      const response = await fetch(`${API}/api/youtube/suggestions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic: youtubeTopic, channel: youtubeChannel }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Suggestions could not be created')
      const result = await response.json()
      setYoutubeResult(`${result.titles.join('\n')}\n\n${result.description}\n\n${result.hashtags.join(' ')}\n\n${result.note}`)
      setMessage('Suggestions ready. Review and edit before publishing.')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Suggestions could not be created')
    } finally {
      setProcessing(false)
    }
  }

  async function exportVideo() {
    if (!selectedId) {
      setMessage('Select a source video first.')
      return
    }
    setProcessing(true)
    setMessage('Processing export...')
    try {
      const response = await fetch(`${API}/api/export`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_id: Number(selectedId), resolution, aspect, format }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Export failed')
      const result = await response.json()
      setMessage(`Export ready: ${result.name} (${result.resolution_type || 'resolution not reported'})`)
      await onMediaAdded()
      setMedia(await (await fetch(`${API}/api/media`)).json())
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Export failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function processImage() {
    if (!selectedId) {
      setMessage('Select a source image first.')
      return
    }
    setProcessing(true)
    setMessage('Processing image...')
    try {
      const response = await fetch(`${API}/api/image/process`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_id: Number(selectedId), operation: imageOperation, max_size: 2048, format: 'png' }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Image processing failed')
      const result = await response.json()
      setMessage(`Image ready: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Image processing failed')
    } finally {
      setProcessing(false)
    }
  }

  async function generateAIImage(operation: 'text-to-image' | 'image-to-image') {
    if (!imagePrompt.trim()) {
      setMessage('Describe the image you want to generate.')
      return
    }
    if (operation === 'image-to-image' && !selectedId) {
      setMessage('Choose a source image for image-to-image generation.')
      return
    }
    setProcessing(true)
    setMessage('Generating with local SD-Turbo…')
    try {
      const response = await fetch(`${API}/api/image/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: imagePrompt, operation,
          media_id: operation === 'image-to-image' ? Number(selectedId) : undefined,
          width: 512, height: 512,
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'AI image generation failed.')
      setLatestGeneratedImageId(result.id)
      setMessage(`Generated ${result.resolution} image with ${result.generation} on ${result.device}: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'AI image generation failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function exportGeneratedImage() {
    if (!latestGeneratedImageId) {
      setMessage('Generate an image before exporting it.')
      return
    }
    setProcessing(true)
    setMessage(`Resizing image for ${imageExportResolution} export…`)
    try {
      const response = await fetch(`${API}/api/image/export-resolution`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          media_id: latestGeneratedImageId,
          resolution: imageExportResolution,
          aspect: imageExportAspect,
          format: 'jpg',
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Image export failed.')
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
      setMessage(`Export ready: ${result.resolution} (${result.name}). Lanczos resizing does not add model-generated detail; download it from Downloads.`)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Image export failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function generateThumbnails() {
    if (!selectedId) {
      setMessage('Upload or select a video before creating thumbnails.')
      return
    }
    setProcessing(true)
    setMessage('Analyzing video frames and ranking thumbnail candidates…')
    try {
      const response = await fetch(`${API}/api/video/thumbnails`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_id: Number(selectedId), count: thumbnailCount }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Thumbnail generation failed.')
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
      setMessage(`${result.thumbnails.length} 1920 × 1080 thumbnails created from ${result.sampled_frames} analyzed frames. Find, preview, and download them in Downloads.`)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Thumbnail generation failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function generateMotionClip() {
    if (!story.trim()) {
      setMessage('Describe the clip first.')
      return
    }
    setProcessing(true)
    setMessage('Generating a still image locally, then rendering its motion clip…')
    try {
      const response = await fetch(`${API}/api/video/text-to-video`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: story,
          duration_seconds: motionDuration,
          resolution,
          aspect,
          format,
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Local motion clip generation failed.')
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
      setMessage(`Motion clip ready: ${result.name}, ${result.resolution}. This is a real SD-Turbo still with pan/zoom animation, not temporal AI video; output is upscaled from 512×512.`)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Local motion clip generation failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function generateSubtitles() {
    const source = media.find(item => item.id === Number(selectedId))
    if (!source || !['audio', 'video'].includes(source.kind)) {
      setMessage('Choose an audio or video source before generating subtitles.')
      return
    }
    setProcessing(true)
    setMessage('Transcribing locally with Whisper…')
    try {
      const response = await fetch(`${API}/api/subtitles/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_id: source.id, language: language === 'Other' ? null : language.toLowerCase() }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Subtitle generation failed.')
      setMessage(`Subtitles ready: ${result.name} (${result.language}, ${result.device}). Download from Downloads.`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Subtitle generation failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function createStoryVideo() {
    if (!story.trim()) {
      setMessage('Enter a story first.')
      return
    }
    setProcessing(true)
    setMessage('Creating scene cards and video...')
    try {
      const response = await fetch(`${API}/api/story/video`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ story, language, narration: storyNarration, resolution, aspect, format, music: storyMusic, subtitles: true }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Story video creation failed')
      const result = await response.json()
      setMessage(`Story video ready: ${result.name} (${result.scenes} scenes, ${result.resolution_type || 'resolution not reported'})`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Story video creation failed')
    } finally {
      setProcessing(false)
    }
  }

  async function synthesizeVoice() {
    if (!voiceText.trim()) {
      setMessage('Enter the narration text.')
      return
    }
    setProcessing(true)
    setMessage('Generating narration...')
    try {
      const response = await fetch(`${API}/api/voice/synthesize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: voiceText, language, voice, pitch: voicePitch, speed: voiceSpeed, echo: voiceEcho, consent: true }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Voice synthesis failed')
      const result = await response.json()
      setMessage(`Voice ready: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Voice synthesis failed')
    } finally {
      setProcessing(false)
    }
  }

  async function generateMusic() {
    setProcessing(true)
    setMessage('Generating background music...')
    try {
      const response = await fetch(`${API}/api/music/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ style: musicStyle, duration: musicDuration, volume: musicVolume }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Music generation failed')
      const result = await response.json()
      setMessage(`Music ready: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Music generation failed')
    } finally {
      setProcessing(false)
    }
  }

  async function generateSoundEffect() {
    setProcessing(true)
    setMessage('Generating sound effect...')
    try {
      const response = await fetch(`${API}/api/sound-effect/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ effect: soundEffect, duration: 2 }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Sound effect generation failed')
      const result = await response.json()
      setMessage(`Sound effect ready: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Sound effect generation failed')
    } finally {
      setProcessing(false)
    }
  }

  async function trimVideo() {
    if (!selectedId) {
      setMessage('Select a source video first.')
      return
    }
    setProcessing(true)
    setMessage('Editing video...')
    try {
      const response = await fetch(`${API}/api/video/trim`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          media_id: Number(selectedId), start: trimStart, end: trimEnd, aspect, resolution, format,
          speed: videoSpeed, preset: editorPreset, overlay_text: overlayText,
        }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Video editing failed')
      const result = await response.json()
      setMessage(`Edited video ready: ${result.name} (${result.resolution_type || 'resolution not reported'})`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Video editing failed')
    } finally {
      setProcessing(false)
    }
  }

  async function mergeVideos() {
    if (selectedVideoIds.length < 2) {
      setMessage('Select at least two clips to merge.')
      return
    }
    setProcessing(true)
    setMessage(`Merging ${selectedVideoIds.length} clips...`)
    try {
      const response = await fetch(`${API}/api/video/merge`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_ids: selectedVideoIds.map(Number), aspect, resolution, format, transition: clipTransition }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Video merge failed')
      const result = await response.json()
      setMessage(`Merged video ready: ${result.name} (${result.resolution_type} ${resolution})`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Video merge failed')
    } finally {
      setProcessing(false)
    }
  }

  async function mixAudio() {
    if (selectedAudioIds.length < 2) {
      setMessage('Select at least two audio tracks to mix.')
      return
    }

    setProcessing(true)
    setMessage('Mixing audio tracks...')
    try {
      const response = await fetch(`${API}/api/audio/mix`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_ids: selectedAudioIds.map(Number), volume: musicVolume }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Audio mix failed')
      const result = await response.json()
      setMessage(`Audio mix ready: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Audio mix failed')
    } finally {
      setProcessing(false)
    }
  }

  async function processAudio() {
    if (!selectedId) {
      setMessage('Select an audio file first.')
      return
    }
    setProcessing(true)
    setMessage('Processing audio...')
    try {
      const response = await fetch(`${API}/api/audio/process`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          media_id: Number(selectedId), start: trimStart, end: trimEnd,
          speed: audioSpeed, volume: audioVolume, noise_reduction: noiseReduction,
          echo: voiceEcho, format: 'mp3',
        }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Audio processing failed')
      const result = await response.json()
      setMessage(`Processed audio ready: ${result.name}`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Audio processing failed')
    } finally {
      setProcessing(false)
    }
  }

  async function splitVideo() {
    if (!selectedId) {
      setMessage('Select a source video first.')
      return
    }
    setProcessing(true)
    setMessage('Splitting video...')
    try {
      const response = await fetch(`${API}/api/video/split`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_id: Number(selectedId), split_time: splitTime, format }),
      })
      if (!response.ok) throw new Error((await response.json()).detail || 'Video split failed')
      const result = await response.json()
      setMessage(`Split complete: ${result.parts.length} video parts ready`)
      setMedia(await (await fetch(`${API}/api/media`)).json())
      await onMediaAdded()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Video split failed')
    } finally {
      setProcessing(false)
    }
  }

  async function startRecording() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setMessage('Audio recording is not supported in this browser or desktop runtime.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const recorder = new MediaRecorder(stream)
      const chunks: BlobPart[] = []
      recorder.ondataavailable = event => {
        if (event.data.size) chunks.push(event.data)
      }
      recorder.onerror = () => {
        stream.getTracks().forEach(track => track.stop())
        setRecording(false)
        setMessage('Audio recording failed.')
      }
      recorder.onstop = async () => {
        stream.getTracks().forEach(track => track.stop())
        setRecording(false)
        if (!chunks.length) return
        const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' })
        const form = new FormData()
        form.append('file', blob, `recording-${Date.now()}.webm`)
        try {
          const response = await fetch(`${API}/api/media/upload?kind=audio`, { method: 'POST', body: form })
          if (!response.ok) throw new Error((await response.json()).detail || 'Recording upload failed')
          setMessage('Voice recording saved to local media.')
          setMedia(await (await fetch(`${API}/api/media`)).json())
          await onMediaAdded()
        } catch (error) {
          setMessage(error instanceof Error ? error.message : 'Recording upload failed')
        }
      }
      recorderRef.current = recorder
      recorder.start()
      setRecording(true)
      setMessage('Recording…')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Microphone access was denied.')
    }
  }

  function stopRecording() {
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop()
  }

  async function createCharacter() {
    if (!characterName.trim()) {
      setMessage('Enter a character name.')
      return
    }
    const response = await fetch(`${API}/api/characters`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: characterName.trim(),
        description: characterDescription.trim(),
        media_id: characterImageId ? Number(characterImageId) : null,
      }),
    })
    if (!response.ok) {
      setMessage('Could not save character.')
      return
    }
    setCharacterName('')
    setCharacterDescription('')
    setCharacterImageId('')
    setCharacters(await (await fetch(`${API}/api/characters`)).json())
    setMessage('Character saved to the local character library.')
  }

  return (
    <>
      <div className="page-heading"><div><p className="eyebrow">CREATOR TOOL</p><h1>{title}</h1></div></div>
      <section className="tool-grid">
        <div className="panel tool-input">
          <div className="panel-head"><h3>1. Input</h3></div>
          <label className="dropzone">
            <input type="file" multiple accept="image/*,video/*,audio/*" onChange={event => upload(event.target.files)} />
            <FolderOpen size={28} />
            <strong>{uploading ? 'Uploading...' : 'Upload or drop media'}</strong>
            <span>Images, videos and audio stay on this computer</span>
          </label>
          {title === 'Video Editor' || title === 'Gaming Studio' || title === 'Thumbnail Generator' ? (
            <>
              <label className="field"><span>Source video</span><select value={selectedId} onChange={event => setSelectedId(event.target.value)}>
                <option value="">Choose uploaded video</option>
                {media.filter(item => item.kind === 'video').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></label>
              {title === 'Video Editor' && <label className="field"><span>Timeline clips (select 2–10, Ctrl-click)</span><select multiple size={5} value={selectedVideoIds} onChange={event => setSelectedVideoIds(Array.from(event.currentTarget.selectedOptions, option => option.value))}>
                {media.filter(item => item.kind === 'video').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></label>}
              {title === 'Video Editor' && <label className="field"><span>Timeline audio tracks (Ctrl-click, up to 8)</span><select multiple size={5} value={selectedAudioIds} onChange={event => setSelectedAudioIds(Array.from(event.currentTarget.selectedOptions, option => option.value).slice(0, 8))}>
                {media.filter(item => item.kind === 'audio').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></label>}
            </>
          ) : title === 'Image Studio' ? (
            <label className="field"><span>Source image</span><select value={selectedId} onChange={event => setSelectedId(event.target.value)}>
              <option value="">Choose uploaded image</option>
              {media.filter(item => item.kind === 'image').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
          ) : title === 'Text to Video' ? (
            <label className="field"><span>Video prompt</span><textarea value={story} onChange={event => setStory(event.target.value)} placeholder="Describe the video you want to generate" /></label>
          ) : title === 'Voice Studio' ? (
            <label className="field"><span>Source audio</span><select value={selectedId} onChange={event => setSelectedId(event.target.value)}>
              <option value="">Choose uploaded audio</option>
              {media.filter(item => item.kind === 'audio').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
          ) : title === 'Music Studio' ? (
            <label className="field"><span>Tracks to mix (select 2–8)</span><select multiple size={5} value={selectedAudioIds} onChange={event => setSelectedAudioIds(Array.from(event.currentTarget.selectedOptions, option => option.value))}>
              {media.filter(item => item.kind === 'audio').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
          ) : title === 'YouTube Tools' ? (
            <label className="field"><span>Video topic</span><textarea value={youtubeTopic} onChange={event => setYoutubeTopic(event.target.value)} placeholder="Describe the video topic" /></label>
          ) : title === 'Character Library' ? (
            <>
              <label className="field"><span>Character name</span><input value={characterName} onChange={event => setCharacterName(event.target.value)} placeholder="e.g. Milo the Explorer" /></label>
              <label className="field"><span>Description</span><input value={characterDescription} onChange={event => setCharacterDescription(event.target.value)} placeholder="Appearance, outfit, personality" /></label>
              <label className="field"><span>Character image (optional)</span><select value={characterImageId} onChange={event => setCharacterImageId(event.target.value)}>
                <option value="">No image</option>
                {media.filter(item => item.kind === 'image').map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></label>
              {characters.length > 0 && <div className="limitation"><strong>Saved characters</strong><span>{characters.map(character => character.name).join(' • ')}</span></div>}
            </>
          ) : null}
        </div>
        <div className="panel tool-input">
          <div className="panel-head"><h3>2. Settings</h3></div>
          {title === 'Video Editor' || title === 'Gaming Studio' ? (
            <>
              <label className="field"><span>Start time (HH:MM:SS)</span><input value={trimStart} onChange={event => setTrimStart(event.target.value)} /></label>
              <label className="field"><span>End time (optional)</span><input value={trimEnd} onChange={event => setTrimEnd(event.target.value)} placeholder="00:00:30" /></label>
              {title === 'Video Editor' && <label className="field"><span>Split time (HH:MM:SS)</span><input value={splitTime} onChange={event => setSplitTime(event.target.value)} /></label>}
              <label className="field"><span>Resolution</span><select value={resolution} onChange={event => setResolution(event.target.value)}><option>480p</option><option>720p</option><option>1080p</option><option>1440p</option><option>2160p</option></select></label>
              <label className="field"><span>Aspect ratio</span><select value={aspect} onChange={event => setAspect(event.target.value)}><option>16:9</option><option>9:16</option><option>1:1</option><option>4:5</option></select></label>
              <label className="field"><span>Speed ({videoSpeed}x)</span><input type="range" min="0.5" max="2" step="0.1" value={videoSpeed} onChange={event => setVideoSpeed(Number(event.target.value))} /></label>
              {title === 'Gaming Studio' && <label className="field"><span>Editing preset</span><select value={editorPreset} onChange={event => setEditorPreset(event.target.value as typeof editorPreset)}><option value="standard">Standard</option><option value="gta5-highlights">GTA 5 Highlights (color/saturation)</option><option value="wwe2k25-match">WWE 2K25 Match (contrast)</option></select></label>}
              {(title === 'Video Editor' || title === 'Gaming Studio') && <label className="field"><span>Title overlay (optional, fades in)</span><input maxLength={100} value={overlayText} onChange={event => setOverlayText(event.target.value)} placeholder="Add a short title" /></label>}
              {title === 'Video Editor' && <label className="field"><span>Clip transition</span><select value={clipTransition} onChange={event => setClipTransition(event.target.value as 'cut' | 'fade')}><option value="cut">Cut</option><option value="fade">0.5s crossfade</option></select></label>}
              {title === 'Video Editor' && <div className="limitation"><strong>Local timeline tools</strong><span>Merge selected clips in order, add fade transitions, trim/speed clips, add fade-in titles and mix an audio track. NVENC is used when available.</span></div>}
              {title === 'Video Editor' && <>
                <label className="field"><span>Audio volume ({musicVolume.toFixed(2)})</span><input type="range" min="0.05" max="1" step="0.05" value={musicVolume} onChange={event => setMusicVolume(Number(event.target.value))} /></label>
                {selectedAudioIds.map(id => {
                  const track = media.find(item => item.id === Number(id))
                  return <div className="timeline-track" key={id}>
                    <strong>{track?.name || `Audio ${id}`}</strong>
                    <label className="field"><span>Track start (seconds)</span><input type="number" min="0" max="600" value={trackOffsets[id] ?? 0} onChange={event => setTrackOffsets(current => ({ ...current, [id]: Number(event.target.value) }))} /></label>
                    <label className="field"><span>Track volume</span><input type="range" min="0" max="2" step="0.05" value={trackVolumes[id] ?? musicVolume} onChange={event => setTrackVolumes(current => ({ ...current, [id]: Number(event.target.value) }))} /></label>
                  </div>
                })}
              </>}
              <label className="field"><span>Format</span><select value={format} onChange={event => setFormat(event.target.value as 'mp4' | 'mov' | 'webm')}><option value="mp4">MP4</option><option value="mov">MOV</option><option value="webm">WEBM</option></select></label>
            </>
          ) : title === 'Thumbnail Generator' ? (
            <>
              <label className="field"><span>Thumbnail candidates</span><select value={thumbnailCount} onChange={event => setThumbnailCount(Number(event.target.value))}>
                {[1, 2, 3, 4, 5, 6].map(count => <option key={count} value={count}>{count}</option>)}
              </select></label>
              <div className="limitation"><strong>1080p YouTube-ready images</strong><span>Samples up to 36 frames, ranks sharpness, contrast, color, and exposure, then crops the best frames to 1920 × 1080. This is transparent local image analysis, not generative AI.</span></div>
            </>
          ) : title === 'Image Studio' ? (
            <div className="image-settings">
              <label className="field"><span>Image prompt</span><textarea value={imagePrompt} onChange={event => setImagePrompt(event.target.value)} placeholder="Describe the image or edit you want" /></label>
              <label className="field"><span>AI image workflow</span><select value={aiImageMode} onChange={event => setAiImageMode(event.target.value as 'text-to-image' | 'image-to-image')}><option value="text-to-image">Text to image</option><option value="image-to-image">Image to image</option></select></label>
              <label className="field"><span>Export resolution</span><select value={imageExportResolution} onChange={event => setImageExportResolution(event.target.value as '1080p' | '2160p')}><option value="1080p">1080p (1920 × 1080 landscape)</option><option value="2160p">4K (3840 × 2160 landscape)</option></select></label>
              <label className="field"><span>Export aspect ratio</span><select value={imageExportAspect} onChange={event => setImageExportAspect(event.target.value)}><option>16:9</option><option>9:16</option><option>1:1</option></select></label>
              <label className="field"><span>Image tool</span><select value={imageOperation} onChange={event => setImageOperation(event.target.value)}><option value="enhance">Enhance (basic filters)</option><option value="upscale">Upscale 2x (resampling)</option><option value="ai-upscale">AI upscale (Real-ESRGAN, max 4x)</option><option value="thumbnail">Create thumbnail</option><option value="background-remove">Simple solid-background removal</option></select></label>
              <div className="limitation"><strong>Local AI models</strong><span>Text-to-image runs locally with SD-Turbo only when its weights are installed and its license is accepted. Missing models produce an explicit error, never a placeholder. Export resizing can change dimensions, but cannot add generated detail.</span></div>
            </div>
          ) : title === 'Text to Video' ? (
            <div className="image-settings">
              <label className="field"><span>Clip length (2–8 seconds)</span><input type="number" min="2" max="8" value={motionDuration} onChange={event => setMotionDuration(Math.max(2, Math.min(8, Number(event.target.value))))} /></label>
              <label className="field"><span>Export resolution</span><select value={resolution} onChange={event => setResolution(event.target.value)}><option>1080p</option><option>2160p</option></select></label>
              <label className="field"><span>Aspect ratio</span><select value={aspect} onChange={event => setAspect(event.target.value)}><option>16:9</option><option>9:16</option><option>1:1</option></select></label>
              <label className="field"><span>Format</span><select value={format} onChange={event => setFormat(event.target.value as 'mp4' | 'webm')}><option value="mp4">MP4</option><option value="webm">WEBM</option></select></label>
              <div className="limitation" role="status"><strong>Local image-to-motion workflow</strong><span>Uses SD-Turbo to generate one 512×512 image, then animates it with a pan/zoom effect and FFmpeg. This is not a temporal video-generation model. 1080p/4K files are upscaled from that image. SD-Turbo and its optional runtime must already be installed; nothing downloads automatically.</span></div>
            </div>
          ) : title === 'Kids Studio' ? (
            <>
              <label className="field"><span>Story</span><textarea value={story} onChange={event => setStory(event.target.value)} placeholder="Write or paste a story. It will be split into scenes." /></label>
              <label className="field"><span>Language</span><select value={language} onChange={event => setLanguage(event.target.value)}><option>English</option><option>Telugu</option><option>Hindi</option><option>Tamil</option><option>Other</option></select></label>
              <label className="field"><span>Resolution</span><select value={resolution} onChange={event => setResolution(event.target.value)}><option>720p</option><option>1080p</option><option>2160p</option></select></label>
              <label className="field"><span>Aspect ratio</span><select value={aspect} onChange={event => setAspect(event.target.value)}><option>16:9</option><option>9:16</option><option>1:1</option></select></label>
              <label className="field"><span>Narration</span><select value={storyNarration ? 'on' : 'off'} onChange={event => setStoryNarration(event.target.value === 'on')}><option value="on">On (installed Windows voice)</option><option value="off">Off</option></select></label>
              <label className="field"><span>Background music</span><select value={storyMusic ? 'on' : 'off'} onChange={event => setStoryMusic(event.target.value === 'on')}><option value="on">On (procedural instrumental)</option><option value="off">Off</option></select></label>
              <div className="limitation"><strong>Scene visuals</strong><span>Scenes use locally rendered story cards and captions. AI images, character consistency and animated image scenes need an approved local model.</span></div>
            </>
          ) : title === 'Voice Studio' ? (
            <>
              <label className="field"><span>Narration text</span><textarea value={voiceText} onChange={event => setVoiceText(event.target.value)} placeholder="Type text to speak" /></label>
              <label className="field"><span>Language</span><select value={language} onChange={event => setLanguage(event.target.value)}><option>English</option><option>Telugu</option><option>Hindi</option><option>Tamil</option><option>Other</option></select></label>
              <label className="field"><span>Voice</span><select value={voice} onChange={event => setVoice(event.target.value)}><option value="female">Female</option><option value="male">Male</option><option value="cartoon">Cartoon</option><option value="deep">Deep</option><option value="high">High pitched</option><option value="robot">Robot</option><option value="monster">Monster</option></select></label>
              <label className="field"><span>Pitch ({voicePitch})</span><input type="range" min="-12" max="12" value={voicePitch} onChange={event => setVoicePitch(Number(event.target.value))} /></label>
              <label className="field"><span>Speed ({voiceSpeed}x)</span><input type="range" min="0.5" max="2" step="0.1" value={voiceSpeed} onChange={event => setVoiceSpeed(Number(event.target.value))} /></label>
              <label className="field"><span>Echo / reverb</span><select value={voiceEcho ? 'on' : 'off'} onChange={event => setVoiceEcho(event.target.value === 'on')}><option value="off">Off</option><option value="on">On</option></select></label>
              <label className="field"><span>Audio trim start (HH:MM:SS)</span><input value={trimStart} onChange={event => setTrimStart(event.target.value)} /></label>
              <label className="field"><span>Audio trim end (optional)</span><input value={trimEnd} onChange={event => setTrimEnd(event.target.value)} placeholder="00:00:30" /></label>
              <label className="field"><span>Noise reduction</span><select value={noiseReduction ? 'on' : 'off'} onChange={event => setNoiseReduction(event.target.value === 'on')}><option value="off">Off</option><option value="on">Basic filter</option></select></label>
              <label className="field"><span>Audio speed ({audioSpeed}x)</span><input type="range" min="0.5" max="2" step="0.1" value={audioSpeed} onChange={event => setAudioSpeed(Number(event.target.value))} /></label>
              <label className="field"><span>Audio volume ({audioVolume.toFixed(1)}x)</span><input type="range" min="0.1" max="2" step="0.1" value={audioVolume} onChange={event => setAudioVolume(Number(event.target.value))} /></label>
              <div className="limitation"><strong>Voice cloning is not enabled</strong><span>Voice styles use installed Windows speech voices and local audio effects; no voice is cloned or uploaded.</span></div>
            </>
          ) : title === 'Music Studio' ? (
            <>
              <label className="field"><span>Music style</span><select value={musicStyle} onChange={event => setMusicStyle(event.target.value)}><option>Gaming</option><option>Cinematic</option><option>Kids</option><option>Emotional</option><option>Suspense</option><option>Happy</option><option>Adventure</option></select></label>
              <label className="field"><span>Duration (seconds)</span><input type="number" min="1" max="300" value={musicDuration} onChange={event => setMusicDuration(Number(event.target.value))} /></label>
              <label className="field"><span>Volume ({musicVolume.toFixed(2)})</span><input type="range" min="0.05" max="1" step="0.05" value={musicVolume} onChange={event => setMusicVolume(Number(event.target.value))} /></label>
            </>
          ) : title === 'Sound Effects' ? (
            <>
              <label className="field"><span>Effect</span><select value={soundEffect} onChange={event => setSoundEffect(event.target.value)}><option>Whoosh</option><option>Click</option><option>Pop</option><option>Win</option><option>Alert</option><option>Magic</option><option>Footsteps</option><option>Explosion</option><option>Rain</option><option>Thunder</option><option>Wind</option><option>Fire</option><option>Cartoon</option><option>Gaming</option></select></label>
            </>
          ) : title === 'YouTube Tools' ? (
            <>
              <label className="field"><span>Channel type</span><select value={youtubeChannel} onChange={event => setYoutubeChannel(event.target.value)}><option>General</option><option>Gaming</option><option>Kids</option></select></label>
              <div className="limitation"><strong>Offline suggestions</strong><span>Creates editable title, description and hashtag templates without AI, paid services or an upload connection.</span></div>
            </>
          ) : (
            <div className="limitation"><strong>Local processing ready</strong><span>Upload your source media here. AI model generation will appear only after a lightweight compatible model is selected and confirmed.</span></div>
          )}
        </div>
      </section>
      <section className="panel tool-output">
        <div className="panel-head"><h3>3. Preview and download</h3><button className="primary" onClick={
          title === 'Kids Studio' ? createStoryVideo :
          title === 'Text to Video' ? generateMotionClip :
          title === 'Thumbnail Generator' ? generateThumbnails :
          title === 'Voice Studio' ? synthesizeVoice :
          title === 'Music Studio' ? generateMusic :
          title === 'Sound Effects' ? generateSoundEffect :
          title === 'YouTube Tools' ? suggestYouTubeText :
          title === 'Video Editor' || title === 'Gaming Studio' ? trimVideo :
          title === 'Image Studio' ? processImage :
          title === 'Character Library' ? createCharacter :
          () => setMessage('Upload a source or choose a completed local tool.')
        } disabled={processing || title === 'Thumbnail Generator' && !selectedId}>{processing ? 'Processing...' : title === 'Character Library' ? 'Save character' : title === 'Text to Video' ? 'Generate motion clip' : title === 'Thumbnail Generator' ? 'Analyze and create thumbnails' : 'Generate / Process'}</button></div>
        {processing && <div className="progress-indeterminate" role="progressbar" aria-label="Processing task"><span /></div>}
        {title === 'Voice Studio' && <button className="secondary" disabled={processing || !selectedId} onClick={processAudio}>Process selected audio</button>}
        {title === 'Voice Studio' && <button className="secondary" disabled={processing || recording} onClick={startRecording}>Record voice</button>}
        {title === 'Voice Studio' && <button className="secondary" disabled={!recording} onClick={stopRecording}>Stop and save recording</button>}
        {title === 'Video Editor' && <button className="secondary" disabled={processing} onClick={mergeVideos}>Merge selected clips in library order</button>}
        {title === 'Video Editor' && <button className="secondary" disabled={processing || !selectedId} onClick={splitVideo}>Split at entered time</button>}
        {title === 'Video Editor' && <button className="secondary" disabled={processing || !selectedId || !selectedAudioIds.length} onClick={renderTimelineAudio}>Render multi-track audio mix</button>}
        {title === 'Gaming Studio' && <button className="secondary" disabled={processing || !selectedId} onClick={exportVideo}>Export source at selected resolution</button>}
        {title === 'Video Editor' && <button className="secondary" disabled={processing || !selectedId} onClick={generateSubtitles}>Generate subtitles from selected video</button>}
        {title === 'Voice Studio' && <button className="secondary" disabled={processing || !selectedId} onClick={generateSubtitles}>Generate subtitles from selected audio</button>}
        {title === 'Image Studio' && <button className="secondary" disabled={processing} onClick={() => generateAIImage(aiImageMode)}>Generate AI image</button>}
        {title === 'Image Studio' && <button className="secondary" disabled={processing || !latestGeneratedImageId} onClick={exportGeneratedImage}>Export latest generated image</button>}
        {title === 'Music Studio' && <button className="secondary" disabled={processing} onClick={mixAudio}>Mix selected tracks</button>}
        {title === 'YouTube Tools' && youtubeResult && <pre className="output-status">{youtubeResult}</pre>}
        <div className="output-status" role="status" aria-live="polite">{message || 'Ready. No processing has started.'}</div>
      </section>
    </>
  )
}

function DownloadsView({ media, onRefresh }: { media: Array<{ id: number; name: string; kind: string; size: number }>; onRefresh: () => Promise<void> }) {
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [page, setPage] = useState(0)
  const [error, setError] = useState('')
  const pageSize = 20
  const pageCount = Math.ceil(media.length / pageSize)
  const currentPage = pageCount === 0 ? 0 : Math.min(page, pageCount - 1)
  const visibleMedia = media.slice(currentPage * pageSize, (currentPage + 1) * pageSize)

  async function deleteMedia(id: number) {
    if (!window.confirm('Delete this media file from AI Creator Studio? This cannot be undone.')) return
    setDeletingId(id)
    setError('')
    try {
      const response = await fetch(`${API}/api/media/${id}`, { method: 'DELETE' })
      if (!response.ok) throw new Error(await responseError(response, 'Could not delete this file.'))
      await onRefresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not delete this file.')
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <>
      <div className="page-heading"><div><p className="eyebrow">LOCAL OUTPUTS</p><h1>Downloads</h1></div><button className="secondary" onClick={() => { setError(''); onRefresh().catch(reason => setError(reason instanceof Error ? reason.message : 'Could not load downloads.')) }}>Refresh</button></div>
      <section className="panel">
        {error && <p className="location-message" role="alert">{error}</p>}
        {media.length === 0 ? <div className="empty-state"><Download size={28} /><strong>No downloaded media yet</strong><span>Processed exports will appear here</span></div> : visibleMedia.map(item => (
          <div className="download-item" key={item.id}>
            <div className="project-row">
              <div className="project-thumb"><Download size={17} /></div>
              <div><strong>{item.name}</strong><span>{item.kind} · {bytesLabel(item.size)}</span></div>
              <a className="secondary download-link" href={`${API}/api/media/${item.id}/file`} download>Download</a>
              <button className="secondary" disabled={deletingId === item.id} onClick={() => deleteMedia(item.id)}>{deletingId === item.id ? 'Deleting...' : 'Delete'}</button>
            </div>
            {item.kind === 'video' && <video controls preload="none" src={`${API}/api/media/${item.id}/file`} />}
            {item.kind === 'audio' && <audio controls preload="none" src={`${API}/api/media/${item.id}/file`} />}
            {item.kind === 'image' && <img loading="lazy" src={`${API}/api/media/${item.id}/file`} alt={item.name} />}
          </div>
        ))}
        {pageCount > 1 && <div className="download-pagination"><button className="secondary" disabled={currentPage === 0} onClick={() => setPage(current => Math.max(0, current - 1))}>Previous</button><span>Page {currentPage + 1} of {pageCount} · {media.length} files</span><button className="secondary" disabled={currentPage + 1 >= pageCount} onClick={() => setPage(current => Math.min(pageCount - 1, current + 1))}>Next</button></div>}
      </section>
    </>
  )
}

function StorageView({ mode, categories, total, free, locations, onMode, onCleanup, onSaveLocations }: {
  mode: StorageMode
  categories: StorageCategory[]
  total: number
  free: number
  locations: StorageLocations
  onMode: (mode: StorageMode) => void
  onCleanup: () => void
  onSaveLocations: (models: string, cache: string) => Promise<void>
}) {
  const [modelsPath, setModelsPath] = useState(locations.models)
  const [cachePath, setCachePath] = useState(locations.cache)
  const [savingLocations, setSavingLocations] = useState(false)
  const [locationMessage, setLocationMessage] = useState('')

  async function saveLocations() {
    setSavingLocations(true)
    setLocationMessage('')
    try {
      await onSaveLocations(modelsPath, cachePath)
      setLocationMessage('Storage locations saved.')
    } catch (error) {
      setLocationMessage(error instanceof Error ? error.message : 'Could not save storage locations.')
    } finally {
      setSavingLocations(false)
    }
  }

  return (
    <>
      <div className="page-heading"><div><p className="eyebrow">SYSTEM</p><h1>Storage</h1></div><button className="secondary" onClick={onCleanup}><Trash2 size={16} /> Clean cache</button></div>
      <section className="storage-summary">
        <div><span>Used by AI Creator Studio</span><strong>{bytesLabel(total)}</strong></div>
        <div><span>Free disk space</span><strong>{bytesLabel(free)}</strong></div>
      </section>
      <section className="panel storage-category-panel">
        <div className="panel-head"><h3>Storage breakdown</h3></div>
        {categories.map((category, index) => (
          <div className="storage-row" key={category.name}>
            <div className="storage-dot" style={{ opacity: 1 - index * 0.11 }} />
            <div><strong>{category.name}</strong><span>{category.detail}</span></div>
            <b>{bytesLabel(category.size)}</b>
          </div>
        ))}
      </section>
      <ModelManager />
      <section className="panel mode-panel">
        <div className="panel-head"><h3>Storage mode</h3></div>
        <div className="mode-grid">
          {[
            ['space', 'Space Saver', 'Lightweight models and minimal previews'],
            ['balanced', 'Balanced', 'Useful quality with controlled cache'],
            ['quality', 'Quality', 'Best compatible models, larger cache'],
          ].map(([value, title, detail]) => (
            <button key={value} className={mode === value ? 'mode-card selected' : 'mode-card'} onClick={() => onMode(value as StorageMode)}>
              <span className="radio">{mode === value && <X size={11} />}</span>
              <strong>{title}</strong><p>{detail}</p>
            </button>
          ))}
        </div>
      </section>
      <section className="panel location-panel">
        <div><h3>Storage locations</h3><p>Use absolute paths. Choose a dedicated cache folder; changing paths does not move existing files.</p></div>
        <label className="field"><span>Model folder</span><input value={modelsPath} onChange={event => setModelsPath(event.target.value)} /></label>
        <label className="field"><span>Cache folder (safe to clean)</span><input value={cachePath} onChange={event => setCachePath(event.target.value)} /></label>
        <button className="secondary" disabled={savingLocations} onClick={saveLocations}>{savingLocations ? 'Saving...' : 'Save locations'}</button>
        {locationMessage && <p className="location-message">{locationMessage}</p>}
      </section>
    </>
  )
}

type ModelInfo = {
  id: string
  name: string
  license: string
  path: string
  ready: boolean
  size_bytes: number
  estimated_bytes: number
}
type ModelJob = {
  id: string
  model_id: string
  status: string
  message: string
  current_bytes: number
  total_bytes: number
  current_file: string
}
type ModelInventory = {
  models: ModelInfo[]
  jobs: ModelJob[]
  runtime: { torch_installed: boolean; cuda_available: boolean; gpu: string | null; cuda_runtime: string | null }
}

function ModelManager() {
  const [inventory, setInventory] = useState<ModelInventory | null>(null)
  const [licenseAccepted, setLicenseAccepted] = useState(false)
  const [error, setError] = useState('')

  async function loadInventory(): Promise<ModelInventory> {
    const response = await fetch(`${API}/api/models`)
    if (!response.ok) throw new Error('Could not read local model status.')
    return response.json()
  }

  async function refresh() {
    setInventory(await loadInventory())
  }

  useEffect(() => {
    loadInventory().then(setInventory).catch(reason => setError(reason instanceof Error ? reason.message : 'Model status unavailable.'))
  }, [])

  useEffect(() => {
    if (!inventory?.jobs.some(job => ['starting', 'downloading'].includes(job.status))) return
    const timer = window.setInterval(() => {
      loadInventory().then(setInventory).catch(reason => setError(reason instanceof Error ? reason.message : 'Could not refresh model download.'))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [inventory?.jobs])

  async function startDownload(model: ModelInfo) {
    setError('')
    try {
      const response = await fetch(`${API}/api/models/${model.id}/download`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ license_acknowledged: model.id === 'sd-turbo' && licenseAccepted }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Model download could not start.')
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Model download could not start.')
    }
  }

  async function cancelDownload(jobId: string) {
    try {
      const response = await fetch(`${API}/api/models/jobs/${jobId}/cancel`, { method: 'POST' })
      if (!response.ok) throw new Error((await response.json()).detail || 'Could not cancel download.')
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not cancel download.')
    }
  }

  return (
    <section className="panel storage-category-panel">
      <div className="panel-head"><h3>Local AI models</h3></div>
      <p className="location-message">
        {inventory
          ? inventory.runtime.cuda_available
            ? `GPU ready: ${inventory.runtime.gpu} (${inventory.runtime.cuda_runtime})`
            : inventory.runtime.torch_installed
              ? 'CUDA is not available; AI processing will use the CPU.'
              : 'AI runtime is not installed; only the existing CPU tools are available.'
          : 'Checking local AI runtime…'}
      </p>
      {inventory?.models.map(model => {
        const job = inventory.jobs.find(item => item.model_id === model.id && ['starting', 'downloading'].includes(item.status))
        const percent = job?.total_bytes ? Math.min(100, Math.round(job.current_bytes / job.total_bytes * 100)) : 0
        return (
          <div className="storage-row model-row" key={model.id}>
            <div className="storage-dot" />
            <div className="model-details">
              <strong>{model.name}</strong>
              <span>{model.ready ? `Installed · ${bytesLabel(model.size_bytes)}` : `Not installed · about ${bytesLabel(model.estimated_bytes)}`}</span>
              <span>License: {model.license}</span>
              <span>{model.path}</span>
              {job && <>
                <span>{job.message}{job.current_file ? ` · ${job.current_file}` : ''}</span>
                <div className="progress"><span style={{ width: `${percent}%` }} /></div>
                {job.total_bytes > 0 && <span>{bytesLabel(job.current_bytes)} / {bytesLabel(job.total_bytes)} ({percent}%)</span>}
                <button className="secondary" onClick={() => cancelDownload(job.id)}>Cancel download</button>
              </>}
              {!model.ready && !job && <button
                className="secondary"
                disabled={model.id === 'sd-turbo' && !licenseAccepted}
                onClick={() => startDownload(model)}
              >Download free model</button>}
              {job && !['starting', 'downloading'].includes(job.status) && <span>{job.status}: {job.message}</span>}
            </div>
          </div>
        )
      })}
      {inventory?.models.some(model => model.id === 'sd-turbo' && !model.ready) && (
        <label className="field license-ack">
          <input type="checkbox" checked={licenseAccepted} onChange={event => setLicenseAccepted(event.target.checked)} />
          <span>I have reviewed and accept the Stability AI Community License; its commercial-use conditions apply.</span>
        </label>
      )}
      {error && <p className="location-message" role="alert">{error}</p>}
    </section>
  )
}

export default App
