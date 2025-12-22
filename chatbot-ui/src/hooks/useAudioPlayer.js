import { useRef, useCallback, useState } from 'react'

// WAV header size
const WAV_HEADER_SIZE = 44

export function useAudioPlayer({ sampleRate = 24000 } = {}) {
  const audioContextRef = useRef(null)
  const audioQueueRef = useRef([])
  const currentSourceRef = useRef(null)
  const isPlayingRef = useRef(false)
  const [isPlaying, setIsPlaying] = useState(false)

  // Buffer to accumulate WAV data per sentence
  const sentenceBuffersRef = useRef({})
  const currentSentenceRef = useRef(-1)
  const playedSentencesRef = useRef(new Set())

  const getAudioContext = useCallback(() => {
    if (!audioContextRef.current || audioContextRef.current.state === 'closed') {
      audioContextRef.current = new (window.AudioContext || window.webkitAudioContext)()
    }
    // Resume if suspended (browser autoplay policy)
    if (audioContextRef.current.state === 'suspended') {
      audioContextRef.current.resume()
    }
    return audioContextRef.current
  }, [])

  const startSentence = useCallback((sentenceIndex, totalSentences) => {
    // Initialize buffer for this sentence
    sentenceBuffersRef.current[sentenceIndex] = {
      chunks: [],
      totalSize: 0,
      isComplete: false,
    }
    console.log(`[AudioPlayer] Starting sentence ${sentenceIndex + 1}/${totalSentences}`)
  }, [])

  const addAudioChunk = useCallback((chunkData) => {
    // Find the current sentence being received (last incomplete one)
    const sentenceIndices = Object.keys(sentenceBuffersRef.current).map(Number).sort((a, b) => a - b)
    const currentIndex = sentenceIndices.find(i => !sentenceBuffersRef.current[i].isComplete)

    if (currentIndex !== undefined) {
      const buffer = sentenceBuffersRef.current[currentIndex]
      buffer.chunks.push(new Uint8Array(chunkData))
      buffer.totalSize += chunkData.byteLength
      console.log(`[AudioPlayer] Added chunk to sentence ${currentIndex}, total: ${buffer.totalSize} bytes`)
    } else {
      console.warn('[AudioPlayer] Received chunk but no active sentence buffer!')
    }
  }, [])

  const endSentence = useCallback((sentenceIndex) => {
    if (sentenceBuffersRef.current[sentenceIndex]) {
      sentenceBuffersRef.current[sentenceIndex].isComplete = true
      console.log(`[AudioPlayer] Sentence ${sentenceIndex} complete, size: ${sentenceBuffersRef.current[sentenceIndex].totalSize} bytes`)

      // Try to play if this is the next sentence to play
      tryPlayNext()
    }
  }, [])

  const tryPlayNext = useCallback(() => {
    if (isPlayingRef.current) return

    // Find next sentence to play
    const nextIndex = currentSentenceRef.current + 1
    const buffer = sentenceBuffersRef.current[nextIndex]

    if (buffer && buffer.isComplete && !playedSentencesRef.current.has(nextIndex)) {
      playSentence(nextIndex)
    }
  }, [])

  const playSentence = useCallback(async (sentenceIndex) => {
    const buffer = sentenceBuffersRef.current[sentenceIndex]
    if (!buffer || !buffer.isComplete) return

    isPlayingRef.current = true
    setIsPlaying(true)
    currentSentenceRef.current = sentenceIndex
    playedSentencesRef.current.add(sentenceIndex)

    try {
      const ctx = getAudioContext()

      // Combine chunks into single buffer
      const totalSize = buffer.totalSize
      const combinedBuffer = new Uint8Array(totalSize)
      let offset = 0
      for (const chunk of buffer.chunks) {
        combinedBuffer.set(chunk, offset)
        offset += chunk.length
      }

      // Parse WAV data
      const audioBuffer = await decodeWavData(ctx, combinedBuffer)

      if (audioBuffer) {
        // Create and play source
        const source = ctx.createBufferSource()
        source.buffer = audioBuffer
        source.connect(ctx.destination)
        currentSourceRef.current = source

        source.onended = () => {
          isPlayingRef.current = false
          currentSourceRef.current = null

          // Clean up played buffer
          delete sentenceBuffersRef.current[sentenceIndex]

          // Try to play next sentence
          tryPlayNext()

          // Update playing state if no more sentences
          const hasMoreSentences = Object.values(sentenceBuffersRef.current).some(b => b.isComplete)
          if (!hasMoreSentences) {
            setIsPlaying(false)
          }
        }

        source.start()
        console.log(`[AudioPlayer] Playing sentence ${sentenceIndex}`)
      } else {
        isPlayingRef.current = false
        setIsPlaying(false)
        tryPlayNext()
      }
    } catch (error) {
      console.error('[AudioPlayer] Error playing sentence:', error)
      isPlayingRef.current = false
      setIsPlaying(false)
      tryPlayNext()
    }
  }, [getAudioContext, tryPlayNext])

  const decodeWavData = useCallback(async (ctx, wavData) => {
    try {
      // Decode using Web Audio API
      const arrayBuffer = wavData.buffer.slice(
        wavData.byteOffset,
        wavData.byteOffset + wavData.byteLength
      )
      return await ctx.decodeAudioData(arrayBuffer)
    } catch (error) {
      console.error('[AudioPlayer] Failed to decode audio:', error)
      return null
    }
  }, [])

  const stop = useCallback(() => {
    if (currentSourceRef.current) {
      try {
        currentSourceRef.current.stop()
      } catch (e) {
        // Already stopped
      }
      currentSourceRef.current = null
    }
    isPlayingRef.current = false
    setIsPlaying(false)
  }, [])

  const clearQueue = useCallback(() => {
    stop()
    sentenceBuffersRef.current = {}
    currentSentenceRef.current = -1
    playedSentencesRef.current.clear()
    audioQueueRef.current = []
    console.log('[AudioPlayer] Queue cleared')
  }, [stop])

  const reset = useCallback(() => {
    clearQueue()
    if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
      audioContextRef.current.close()
      audioContextRef.current = null
    }
  }, [clearQueue])

  return {
    isPlaying,
    startSentence,
    addAudioChunk,
    endSentence,
    stop,
    clearQueue,
    reset,
    getAudioContext,
  }
}
