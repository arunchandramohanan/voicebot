import { useState, useRef, useCallback, useEffect } from 'react'

const WS_RECONNECT_DELAY = 2000
const MAX_RECONNECT_ATTEMPTS = 5

export function useWebSocketConversation({
  onTranscription,
  onTranscribing,
  onLLMStart,
  onLLMContent,
  onThinking,
  onAudioStart,
  onAudioChunk,
  onAudioEnd,
  onComplete,
  onError,
  onInterrupted,
  autoConnect = true,
}) {
  const [isConnected, setIsConnected] = useState(false)
  const [isProcessing, setIsProcessing] = useState(false)
  const wsRef = useRef(null)
  const reconnectAttemptsRef = useRef(0)
  const reconnectTimeoutRef = useRef(null)
  const shouldReconnectRef = useRef(true)
  const isConnectingRef = useRef(false)
  const isMountedRef = useRef(false)
  const connectionIdRef = useRef(0)

  // Store callbacks in refs to avoid dependency issues
  const callbacksRef = useRef({
    onTranscription,
    onTranscribing,
    onLLMStart,
    onLLMContent,
    onThinking,
    onAudioStart,
    onAudioChunk,
    onAudioEnd,
    onComplete,
    onError,
    onInterrupted,
  })

  // Update refs when callbacks change
  useEffect(() => {
    callbacksRef.current = {
      onTranscription,
      onTranscribing,
      onLLMStart,
      onLLMContent,
      onThinking,
      onAudioStart,
      onAudioChunk,
      onAudioEnd,
      onComplete,
      onError,
      onInterrupted,
    }
  })

  const handleMessage = useCallback((message) => {
    const cb = callbacksRef.current
    switch (message.type) {
      case 'transcribing':
        cb.onTranscribing?.()
        break
      case 'transcription':
        cb.onTranscription?.(message.text)
        break
      case 'llm_start':
        setIsProcessing(true)
        cb.onLLMStart?.()
        break
      case 'llm_content':
        cb.onLLMContent?.(message.content)
        break
      case 'thinking':
        cb.onThinking?.(message.content)
        break
      case 'audio_start':
        cb.onAudioStart?.(message.sentence_index, message.total_sentences)
        break
      case 'audio_end':
        cb.onAudioEnd?.(message.sentence_index)
        break
      case 'generation_complete':
        setIsProcessing(false)
        cb.onComplete?.(message.content)
        break
      case 'interrupted':
        setIsProcessing(false)
        cb.onInterrupted?.()
        break
      case 'error':
        setIsProcessing(false)
        cb.onError?.(message.message)
        break
      default:
        console.log('[WS] Unknown message type:', message.type)
    }
  }, [])

  const connect = useCallback(() => {
    // Prevent multiple simultaneous connection attempts
    if (isConnectingRef.current) {
      return
    }
    if (wsRef.current?.readyState === WebSocket.OPEN ||
        wsRef.current?.readyState === WebSocket.CONNECTING) {
      return
    }

    isConnectingRef.current = true
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${protocol}//${window.location.hostname}:3001/ws/conversation`

    console.log('[WS] Connecting to', wsUrl)

    try {
      wsRef.current = new WebSocket(wsUrl)
      wsRef.current.binaryType = 'arraybuffer'

      wsRef.current.onopen = () => {
        isConnectingRef.current = false
        setIsConnected(true)
        reconnectAttemptsRef.current = 0
        console.log('[WS] Connected')
      }

      wsRef.current.onclose = (event) => {
        isConnectingRef.current = false
        setIsConnected(false)
        setIsProcessing(false)
        console.log('[WS] Disconnected', event.code, event.reason)

        // Auto-reconnect if not intentionally closed
        if (shouldReconnectRef.current && reconnectAttemptsRef.current < MAX_RECONNECT_ATTEMPTS) {
          reconnectAttemptsRef.current++
          console.log(`[WS] Reconnecting in ${WS_RECONNECT_DELAY}ms (attempt ${reconnectAttemptsRef.current})`)
          reconnectTimeoutRef.current = setTimeout(connect, WS_RECONNECT_DELAY)
        }
      }

      wsRef.current.onerror = (error) => {
        isConnectingRef.current = false
        console.error('[WS] Error:', error)
        callbacksRef.current.onError?.('WebSocket connection error')
      }

      wsRef.current.onmessage = (event) => {
        if (event.data instanceof ArrayBuffer) {
          console.log('[WS] Received audio chunk:', event.data.byteLength, 'bytes')
          callbacksRef.current.onAudioChunk?.(event.data)
        } else {
          try {
            const message = JSON.parse(event.data)
            console.log('[WS] Received message:', message.type, message)
            handleMessage(message)
          } catch (e) {
            console.error('[WS] Failed to parse message:', e)
          }
        }
      }
    } catch (e) {
      isConnectingRef.current = false
      console.error('[WS] Connection failed:', e)
    }
  }, [handleMessage])

  const disconnect = useCallback(() => {
    shouldReconnectRef.current = false
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current)
      reconnectTimeoutRef.current = null
    }
    if (wsRef.current) {
      wsRef.current.close()
      wsRef.current = null
    }
    isConnectingRef.current = false
  }, [])

  const sendJSON = useCallback((data) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(data))
      return true
    }
    return false
  }, [])

  const sendBytes = useCallback((data) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(data)
      return true
    }
    return false
  }, [])

  const sendAudioStart = useCallback(() => {
    return sendJSON({ type: 'audio_start' })
  }, [sendJSON])

  const sendAudioChunk = useCallback((pcm16Data) => {
    if (pcm16Data instanceof Int16Array) {
      return sendBytes(pcm16Data.buffer)
    }
    return sendBytes(pcm16Data)
  }, [sendBytes])

  const sendAudioEnd = useCallback(() => {
    return sendJSON({ type: 'audio_end' })
  }, [sendJSON])

  const sendTextInput = useCallback((text, enableThinking = false) => {
    return sendJSON({ type: 'text_input', text, enable_thinking: enableThinking })
  }, [sendJSON])

  const sendInterrupt = useCallback(() => {
    return sendJSON({ type: 'interrupt' })
  }, [sendJSON])

  const sendConfig = useCallback((config) => {
    return sendJSON({ type: 'config', config })
  }, [sendJSON])

  const reconnect = useCallback(() => {
    shouldReconnectRef.current = true
    reconnectAttemptsRef.current = 0
    disconnect()
    setTimeout(connect, 100)
  }, [connect, disconnect])

  // Auto-connect on mount only (handles StrictMode double-mount)
  useEffect(() => {
    // Track mount state
    isMountedRef.current = true
    const currentConnectionId = ++connectionIdRef.current

    if (autoConnect) {
      shouldReconnectRef.current = true
      // Small delay to handle StrictMode unmount/remount cycle
      const timer = setTimeout(() => {
        // Only connect if this is still the current mount
        if (isMountedRef.current && connectionIdRef.current === currentConnectionId) {
          connect()
        }
      }, 100)

      return () => {
        clearTimeout(timer)
        isMountedRef.current = false
        shouldReconnectRef.current = false
        disconnect()
      }
    }

    return () => {
      isMountedRef.current = false
      shouldReconnectRef.current = false
      disconnect()
    }
  }, []) // Empty deps - only run on mount/unmount

  return {
    isConnected,
    isProcessing,
    connect,
    disconnect,
    reconnect,
    sendAudioStart,
    sendAudioChunk,
    sendAudioEnd,
    sendTextInput,
    sendInterrupt,
    sendConfig,
  }
}
