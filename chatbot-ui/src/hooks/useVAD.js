import { useState, useEffect, useRef, useCallback } from 'react'

// VAD configuration
const VAD_CONFIG = {
  positiveSpeechThreshold: 0.8,
  negativeSpeechThreshold: 0.3,
  redemptionFrames: 8,
  frameSamples: 1536,
  preSpeechPadFrames: 1,
  minSpeechFrames: 3,
}

export function useVAD({
  onSpeechStart,
  onSpeechEnd,
  onVADMisfire,
  enabled = true,
  autoStart = false,
}) {
  const [isListening, setIsListening] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [vadSupported, setVadSupported] = useState(true)
  const [vadError, setVadError] = useState(null)

  const vadRef = useRef(null)
  const streamRef = useRef(null)
  const audioContextRef = useRef(null)
  const processorRef = useRef(null)
  const audioBufferRef = useRef([])

  // Initialize VAD
  const initVAD = useCallback(async () => {
    if (!enabled) return false

    try {
      // Ensure VAD library is loaded (should be from index.html script tag)
      if (!window.vad) {
        throw new Error('VAD library not loaded. Check index.html.')
      }

      // Use global VAD library loaded from CDN with local model files
      vadRef.current = await window.vad.MicVAD.new({
        ...VAD_CONFIG,
        modelURL: '/silero_vad.onnx',
        workletURL: '/vad.worklet.bundle.min.js',
        onSpeechStart: () => {
          console.log('[VAD] Speech started')
          setIsSpeaking(true)
          audioBufferRef.current = []
          onSpeechStart?.()
        },
        onSpeechEnd: (audio) => {
          console.log('[VAD] Speech ended, audio length:', audio.length)
          setIsSpeaking(false)

          // Convert Float32Array to PCM16 Int16Array
          const pcm16 = new Int16Array(audio.length)
          for (let i = 0; i < audio.length; i++) {
            const s = Math.max(-1, Math.min(1, audio[i]))
            pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7FFF
          }

          onSpeechEnd?.(pcm16)
        },
        onVADMisfire: () => {
          console.log('[VAD] Misfire (too short)')
          setIsSpeaking(false)
          onVADMisfire?.()
        },
      })

      setVadSupported(true)
      setVadError(null)
      console.log('[VAD] Initialized successfully')
      return true
    } catch (error) {
      console.error('[VAD] Initialization failed:', error)
      setVadSupported(false)
      setVadError(error.message)
      return false
    }
  }, [enabled, onSpeechStart, onSpeechEnd, onVADMisfire])

  // Start listening
  const start = useCallback(async () => {
    if (!enabled) return false

    try {
      // Initialize VAD if not already done
      if (!vadRef.current) {
        const initialized = await initVAD()
        if (!initialized) return false
      }

      // Start VAD
      vadRef.current.start()
      setIsListening(true)
      console.log('[VAD] Started listening')
      return true
    } catch (error) {
      console.error('[VAD] Failed to start:', error)
      setVadError(error.message)
      return false
    }
  }, [enabled, initVAD])

  // Stop listening
  const stop = useCallback(() => {
    if (vadRef.current) {
      vadRef.current.pause()
    }
    setIsListening(false)
    setIsSpeaking(false)
    console.log('[VAD] Stopped listening')
  }, [])

  // Destroy VAD instance
  const destroy = useCallback(() => {
    stop()
    if (vadRef.current) {
      vadRef.current.destroy()
      vadRef.current = null
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop())
      streamRef.current = null
    }
    if (audioContextRef.current) {
      audioContextRef.current.close()
      audioContextRef.current = null
    }
  }, [stop])

  // Auto-start if enabled
  useEffect(() => {
    if (autoStart && enabled) {
      start()
    }
    return () => {
      destroy()
    }
  }, [autoStart, enabled])

  return {
    isListening,
    isSpeaking,
    vadSupported,
    vadError,
    start,
    stop,
    destroy,
  }
}

// Fallback: Manual push-to-talk hook for when VAD is not available
export function usePushToTalk({
  onRecordingStart,
  onRecordingEnd,
  sampleRate = 16000,
}) {
  const [isRecording, setIsRecording] = useState(false)
  const mediaRecorderRef = useRef(null)
  const streamRef = useRef(null)
  const audioContextRef = useRef(null)
  const chunksRef = useRef([])

  const startRecording = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: sampleRate,
          echoCancellation: true,
          noiseSuppression: true,
        }
      })
      streamRef.current = stream

      // Create AudioContext for conversion
      audioContextRef.current = new (window.AudioContext || window.webkitAudioContext)({
        sampleRate: sampleRate,
      })

      const mediaRecorder = new MediaRecorder(stream, {
        mimeType: 'audio/webm;codecs=opus',
      })

      chunksRef.current = []

      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          chunksRef.current.push(event.data)
        }
      }

      mediaRecorder.onstop = async () => {
        const blob = new Blob(chunksRef.current, { type: 'audio/webm' })

        // Convert to PCM16 via AudioContext
        try {
          const arrayBuffer = await blob.arrayBuffer()
          const audioBuffer = await audioContextRef.current.decodeAudioData(arrayBuffer)
          const float32Data = audioBuffer.getChannelData(0)

          // Convert to PCM16
          const pcm16 = new Int16Array(float32Data.length)
          for (let i = 0; i < float32Data.length; i++) {
            const s = Math.max(-1, Math.min(1, float32Data[i]))
            pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7FFF
          }

          onRecordingEnd?.(pcm16)
        } catch (error) {
          console.error('[PushToTalk] Error converting audio:', error)
          // Fallback: return the blob
          onRecordingEnd?.(blob)
        }

        // Clean up
        stream.getTracks().forEach(track => track.stop())
      }

      mediaRecorderRef.current = mediaRecorder
      mediaRecorder.start(100) // Collect data every 100ms
      setIsRecording(true)
      onRecordingStart?.()
      console.log('[PushToTalk] Recording started')
    } catch (error) {
      console.error('[PushToTalk] Error starting recording:', error)
    }
  }, [sampleRate, onRecordingStart, onRecordingEnd])

  const stopRecording = useCallback(() => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop()
      setIsRecording(false)
      console.log('[PushToTalk] Recording stopped')
    }
  }, [])

  const cleanup = useCallback(() => {
    stopRecording()
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop())
    }
    if (audioContextRef.current) {
      audioContextRef.current.close()
    }
  }, [stopRecording])

  useEffect(() => {
    return () => cleanup()
  }, [cleanup])

  return {
    isRecording,
    startRecording,
    stopRecording,
    cleanup,
  }
}
