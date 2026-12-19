// alphaTab's score model still has the written voices, rests, ties and effects.
// Render each written bar once. Repeated occurrences have independent clocks.
function prepareSvg(source, ink) {
  const svg = source
    .replaceAll('class="at"', 'font-family="Bravura" font-size="' + ink.engravingSettings.musicFontSize + '"')
    .replace(/stroke: none; font:[^;]*?([\d.]+)px [^;]+;/g,
      'stroke:#FFFCF4; stroke-width:0.32; font-size:$1px; font-family:MiSans;')
  // Older GP files can contain several initial tempos in the same position.
  // The last event at that tick is the effective one, as in the playback map.
  const labels = [...svg.matchAll(/<text x="([-.\d]+)" y="([-.\d]+)" [^>]*>(full| = \d+)<\/text>/g)]
  const tempos = new Set()
  const right = new Map()
  let result = svg
  for (const m of labels.reverse()) {
    const [tag, x, y, text] = m
    let replacement = tag
    if (text === 'full') {
      // A bend followed by a pre-bend can leave less than one word of space.
      const left = Math.min(+x, (right.get(y) ?? Infinity) - 24)
      right.set(y, left)
      replacement = tag.replace('x="' + x + '"', 'x="' + left + '"')
    } else {
      const key = x + ',' + y
      if (tempos.has(key)) replacement = ''
      tempos.add(key)
    }
    result = result.slice(0, m.index) + replacement + result.slice(m.index + tag.length)
  }
  return result
}

function renderBars(a, score, track, profile) {
  const s = new a.Settings()
  Object.assign(s.core, { engine: 'svg', enableLazyLoading: false, useWorkers: false })
  Object.assign(s.display, {
    layoutMode: a.LayoutMode.Page, staveProfile: profile, barsPerRow: 1,
    barCountPerPartial: 1, padding: [24, 0, 9, 0], systemPaddingTop: 5,
    systemPaddingBottom: 6, lastSystemFillThreshold: 0
  })
  // Suppress the printed title page. Keep musical annotations on the staff.
  for (let i = a.NotationElement.ScoreTitle; i <= a.NotationElement.ChordDiagrams; i++) {
    s.notation.elements.set(i, false)
  }
  s.notation.notationMode = a.NotationMode.GuitarPro
  // In 1.9, ShowWithBars groups stems by beat, while ShowWithBeams uses flags.
  s.notation.rhythmMode = profile === a.StaveProfile.Tab
    ? a.TabRhythmMode.ShowWithBars : a.TabRhythmMode.Automatic
  s.notation.elements.set(a.NotationElement.EffectHammerOnPullOffText, true)
  const ink = s.display.resources
  ink.staffLineColor = new a.model.Color(171, 184, 201)
  ink.mainGlyphColor = new a.model.Color(255, 252, 244)
  ink.secondaryGlyphColor = new a.model.Color(222, 230, 246)
  ink.barNumberColor = new a.model.Color(255, 205, 129)
  ink.barSeparatorColor = ink.mainGlyphColor
  ink.scoreInfoColor = ink.mainGlyphColor
  const renderer = new a.rendering.ScoreRenderer(s)
  renderer.width = 780
  const fragments = []
  renderer.partialRenderFinished.on(e => {
    if (e.firstMasterBarIndex >= 0 && e.renderResult) fragments.push(e)
  })
  const pages = {}
  // GP often encodes a synth lead on a guitar track. Remove its guitar
  // octave offset for the keyboard staff only. Keep written 8va markings.
  const staves = track.kind === 'synth' ? score.tracks[track.id].staves : []
  const saved = staves.map(({ displayTranspositionPitch, showTablature, showStandardNotation }) =>
    ({ displayTranspositionPitch, showTablature, showStandardNotation }))
  try {
    for (const staff of staves) {
      staff.displayTranspositionPitch = 0
      staff.showStandardNotation = true
      if (profile === a.StaveProfile.ScoreTab) staff.showTablature = true
    }
    renderer.renderScore(score, [track.id])
    for (const e of fragments) {
      // HTML normally supplies the SMuFL font via CSS. Make the SVG stand alone.
      const svg = prepareSvg(e.renderResult, ink)
      for (let i = e.firstMasterBarIndex; i <= e.lastMasterBarIndex; i++) {
        const bounds = renderer.boundsLookup.findMasterBarByIndex(i)
        if (!bounds) continue
        const points = {}
        for (const bar of bounds.bars) for (const b of bar.beats) {
          points[b.beat.id] = b.onNotesX - e.x
        }
        const { x, w } = bounds.realBounds
        const top = (bounds.bars.at(-1)?.visualBounds.y ?? bounds.visualBounds.y) - e.y
        pages[i + 1] = { svg, width: e.width, height: e.height, top, points, left: x - e.x, right: x + w - e.x }
      }
    }
  } finally {
    staves.forEach((staff, i) => Object.assign(staff, saved[i]))
    renderer.destroy()
  }
  return pages
}

function profilesFor(a, score, track) {
  const { Score, Tab, ScoreTab } = a.StaveProfile
  if (track.kind === 'drums') return { original: Score }
  if (track.kind !== 'synth') return { original: Tab, standard: ScoreTab }

  // GP may assign keyboard pitches default guitar positions on import.
  // Offer TAB only for an explicit TAB staff or a fretted instrument patch.
  const { staves, playbackInfo: { program } } = score.tracks[track.id]
  const [staff] = staves
  const hasTab = staff.showTablature || (program >= 24 && program <= 39)
  const fretted = hasTab && staves.length === 1 && staff.tuning.length && staff.bars.some(bar =>
    bar.voices.some(voice => voice.beats.some(beat =>
      beat.notes.some(note => note.isStringed && note.fret >= 0))))
  return fretted ? { original: Score, standard: ScoreTab } : { original: Score }
}

export function engrave(a, score, tracks) {
  let available = false
  for (const track of tracks) {
    const profiles = profilesFor(a, score, track)
    for (const [name, profile] of Object.entries(profiles)) {
      try {
        const pages = renderBars(a, score, track, profile)
        if (Object.keys(pages).length) {
          track.engraved ??= {}
          track.engraved[name] = pages
          available = true
        }
      } catch (err) {
        // An unsupported track must not break playback of the rest of the song.
        console.error('Notation unavailable', track.id, name, err.message)
      }
    }
  }
  return available
}
