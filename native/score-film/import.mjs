// Keep the desktop export and the live workbench on exactly the same timing map.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { engrave } from './engrave.mjs'

// Decide sticking once for the entire performance. A sliding look-behind
// window alone could reverse the hands halfway through a long snare roll.
function assignSticks(notes) {
  const last = [null, null]
  for (const n of notes) {
    if (n.target === 'Kick' || n.midi === 44) continue
    let side = ['Snare', 'High', 'Crash'].includes(n.target) ? 0 : 1
    const a = last[side], b = last[1 - side]
    if (a && (a.start === n.start ||
        (n.start - a.start < .12 && a.target === n.target && (!b || b.start < a.start)))) {
      side = 1 - side
    }
    if (last[side]?.start === n.start) continue
    n.hand = side
    last[side] = n
  }
}

async function convert(folder, input) {
  const load = name => import(pathToFileURL(join(folder, name)).href)
  const { parseScore, buildSong, isSynth } = await load('score.js')
  const { indexPerformance } = await load('music.js')
  const parsed = input === ':demo:' ? null : parseScore(new Uint8Array(readFileSync(input)), { includeSynths: true })
  const song = parsed ? buildSong(parsed) : (await load('demo.js')).demo
  const dynamics = new Map()
  for (const track of parsed?.score.tracks || []) {
    for (const staff of track.staves) for (const bar of staff.bars) {
      for (const voice of bar.voices) for (const beat of voice.beats) {
        for (const n of beat.notes) {
          dynamics.set(n.id, { dyn: n.dynamics, accent: n.accentuated, rg: n.isLetRing })
        }
      }
    }
  }
  const other = song.backing.filter(t => t.visual).map(t => ({ ...t.visual, id: t.id, volume: t.volume, pan: t.pan }))
  // Keep old project indices stable. Synth lines written on a guitar staff
  // retain their original slot and pitches. Newly supported keys append last.
  const instruments = [
    ...song.tracks.map(t => ({ ...t, kind: parsed && isSynth(parsed.score.tracks[t.id]) ? 'synth' : 'guitar' })),
    ...other.filter(t => t.kind !== 'synth'),
    ...other.filter(t => t.kind === 'synth')
  ]
  const tracks = instruments.map(t => {
    const { id, name, kind, capo = 0, tuning, notes, measures, volume, pan } =
      t.kind === 'synth' ? { ...t, measures: t.bars } : indexPerformance(t)
    const program = parsed?.score.tracks[id].playbackInfo.program ?? (kind === 'guitar' ? 30 : 0)
    for (const n of notes) Object.assign(n, dynamics.get(n.sourceId))
    if (kind === 'drums') assignSticks(notes)
    return {
      id, name, kind, program, volume, pan, capo, tuning: tuning || [], notes,
      // Written durations, voices and rests are separate from sounding MIDI events.
      measures: measures.map(({ notes: onsets, ...bar }) => bar)
    }
  })
  const engraved = !!parsed && engrave(await load('vendor/alphaTab.js'), parsed.score, tracks)
  return { title: song.title || '', artist: parsed?.artist || '', tracks, engraved,
    omitted: song.backing.filter(t => !t.visual).map(t => t.name) }
}

try {
  process.stdout.write(JSON.stringify(await convert(process.argv[2], process.argv[3])))
} catch (err) {
  console.error(err.message || err)
  process.exitCode = 1
}
