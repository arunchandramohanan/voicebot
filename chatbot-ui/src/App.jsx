import { useState, useRef, useEffect, useCallback } from 'react'
import {
  Box,
  Container,
  Paper,
  TextField,
  IconButton,
  Typography,
  Avatar,
  CircularProgress,
  AppBar,
  Toolbar,
  Switch,
  FormControlLabel,
  Collapse,
  Tooltip,
  Select,
  MenuItem,
  FormControl,
  Chip,
} from '@mui/material'
import SendIcon from '@mui/icons-material/Send'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import PersonIcon from '@mui/icons-material/Person'
import PsychologyIcon from '@mui/icons-material/Psychology'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import VolumeUpIcon from '@mui/icons-material/VolumeUp'
import VolumeOffIcon from '@mui/icons-material/VolumeOff'
import WifiIcon from '@mui/icons-material/Wifi'
import WifiOffIcon from '@mui/icons-material/WifiOff'
import StopIcon from '@mui/icons-material/Stop'

import { useWebSocketConversation } from './hooks/useWebSocketConversation'
import { useAudioPlayer } from './hooks/useAudioPlayer'
import { useVAD, usePushToTalk } from './hooks/useVAD'

const API_HOST = window.location.hostname
const VOICE_API_URL = `${window.location.protocol}//${API_HOST}:3001`

function App() {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [enableThinking, setEnableThinking] = useState(false)
  const [expandedThinking, setExpandedThinking] = useState({})
  const [streamingContent, setStreamingContent] = useState('')
  const [streamingThinking, setStreamingThinking] = useState('')

  // Voice state
  const [enableVoiceOutput, setEnableVoiceOutput] = useState(true)
  const [selectedVoice, setSelectedVoice] = useState('default')
  const [availableVoices, setAvailableVoices] = useState([])
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [useVADMode, setUseVADMode] = useState(true)

  const messagesEndRef = useRef(null)

  // Audio player hook
  const audioPlayer = useAudioPlayer()

  // Timing reference for latency measurement
  const timingRef = useRef({ speechEnd: null, llmStart: null, firstAudio: null })

  // WebSocket conversation hook
  const ws = useWebSocketConversation({
    onTranscribing: () => {
      setIsTranscribing(true)
      console.log(`[TIMING] Transcribing started at ${new Date().toISOString()}`)
    },
    onTranscription: (text) => {
      const now = Date.now()
      setIsTranscribing(false)
      console.log(`[TIMING] Transcription received: "${text.substring(0, 50)}..."`)
      if (timingRef.current.speechEnd) {
        console.log(`[TIMING] ASR latency: ${now - timingRef.current.speechEnd}ms`)
      }
      // Add user message
      setMessages(prev => [...prev, { role: 'user', content: text }])
    },
    onLLMStart: () => {
      const now = Date.now()
      timingRef.current.llmStart = now
      timingRef.current.firstAudio = null
      console.log(`[TIMING] LLM generation started`)
      if (timingRef.current.speechEnd) {
        console.log(`[TIMING] Speech-to-LLM-start: ${now - timingRef.current.speechEnd}ms`)
      }
      setStreamingContent('')
      setStreamingThinking('')
      // Clear any previous audio when new response starts
      audioPlayer.clearQueue()
    },
    onLLMContent: (content) => {
      const now = Date.now()
      if (timingRef.current.llmStart) {
        console.log(`[TIMING] LLM content received (${content.length} chars) in ${now - timingRef.current.llmStart}ms`)
      }
      setStreamingContent(content)
    },
    onThinking: (thinking) => {
      setStreamingThinking(thinking)
    },
    onAudioStart: (sentenceIndex, totalSentences) => {
      const now = Date.now()
      if (sentenceIndex === 0 && timingRef.current.llmStart) {
        timingRef.current.firstAudio = now
        const llmToAudio = now - timingRef.current.llmStart
        const totalLatency = timingRef.current.speechEnd ? now - timingRef.current.speechEnd : null
        console.log(`[TIMING] ⚡ FIRST AUDIO started (sentence ${sentenceIndex + 1}/${totalSentences})`)
        console.log(`[TIMING] ⚡ LLM-to-first-audio: ${llmToAudio}ms`)
        if (totalLatency) {
          console.log(`[TIMING] ⚡ TOTAL speech-to-audio: ${totalLatency}ms`)
        }
      } else {
        console.log(`[TIMING] Audio started for sentence ${sentenceIndex + 1}/${totalSentences}`)
      }
      if (enableVoiceOutput) {
        audioPlayer.startSentence(sentenceIndex, totalSentences)
      }
    },
    onAudioChunk: (data) => {
      if (enableVoiceOutput) {
        audioPlayer.addAudioChunk(data)
      }
    },
    onAudioEnd: (sentenceIndex) => {
      console.log(`[TIMING] Audio ended for sentence ${sentenceIndex + 1}`)
      if (enableVoiceOutput) {
        audioPlayer.endSentence(sentenceIndex)
      }
    },
    onComplete: (content) => {
      const now = Date.now()
      if (timingRef.current.llmStart) {
        console.log(`[TIMING] ✓ Generation complete in ${now - timingRef.current.llmStart}ms`)
      }
      if (timingRef.current.speechEnd) {
        console.log(`[TIMING] ✓ Total round-trip: ${now - timingRef.current.speechEnd}ms`)
      }
      setMessages(prev => [...prev, {
        role: 'assistant',
        content: content,
        thinking: streamingThinking || null
      }])
      setStreamingContent('')
      setStreamingThinking('')
    },
    onInterrupted: () => {
      audioPlayer.clearQueue()
      setStreamingContent('')
      setStreamingThinking('')
    },
    onError: (error) => {
      console.error('WebSocket error:', error)
      setIsTranscribing(false)
    },
  })

  // VAD hook for automatic speech detection
  const vad = useVAD({
    enabled: useVADMode && ws.isConnected,
    onSpeechStart: () => {
      console.log(`[TIMING] 🎤 Speech started`)
      // Interrupt if bot is speaking
      if (audioPlayer.isPlaying) {
        audioPlayer.clearQueue()
        ws.sendInterrupt()
      }
      ws.sendAudioStart()
    },
    onSpeechEnd: (pcm16Audio) => {
      timingRef.current.speechEnd = Date.now()
      console.log(`[TIMING] 🎤 Speech ended, sending ${pcm16Audio.length * 2} bytes`)
      ws.sendAudioChunk(pcm16Audio)
      ws.sendAudioEnd()
    },
  })

  // Push-to-talk fallback
  const ptt = usePushToTalk({
    onRecordingStart: () => {
      console.log(`[TIMING] 🎤 PTT recording started`)
      if (audioPlayer.isPlaying) {
        audioPlayer.clearQueue()
        ws.sendInterrupt()
      }
      ws.sendAudioStart()
    },
    onRecordingEnd: (pcm16Audio) => {
      timingRef.current.speechEnd = Date.now()
      console.log(`[TIMING] 🎤 PTT recording ended`)
      if (pcm16Audio instanceof Int16Array) {
        ws.sendAudioChunk(pcm16Audio)
      }
      ws.sendAudioEnd()
    },
  })

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }

  useEffect(() => {
    scrollToBottom()
  }, [messages, streamingContent])

  // Fetch available voices on mount
  useEffect(() => {
    fetch(`${VOICE_API_URL}/voices`)
      .then(res => res.json())
      .then(data => {
        if (data.voices) {
          setAvailableVoices(data.voices)
        }
      })
      .catch(err => console.log('Voice API not available:', err))
  }, [])

  const handleSendMessage = useCallback(() => {
    const text = input.trim()
    if (!text || ws.isProcessing) return

    setMessages(prev => [...prev, { role: 'user', content: text }])
    setInput('')
    ws.sendTextInput(text, enableThinking)
  }, [input, ws, enableThinking])

  const handleKeyPress = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSendMessage()
    }
  }

  const toggleThinking = (index) => {
    setExpandedThinking(prev => ({
      ...prev,
      [index]: !prev[index]
    }))
  }

  const handleMicClick = () => {
    if (useVADMode) {
      // VAD mode: toggle listening
      if (vad.isListening) {
        vad.stop()
      } else {
        vad.start()
      }
    } else {
      // Push-to-talk mode
      if (ptt.isRecording) {
        ptt.stopRecording()
      } else {
        ptt.startRecording()
      }
    }
  }

  const handleInterrupt = () => {
    audioPlayer.clearQueue()
    ws.sendInterrupt()
  }

  const isRecording = useVADMode ? vad.isSpeaking : ptt.isRecording
  const isListening = useVADMode ? vad.isListening : false
  const isLoading = ws.isProcessing || isTranscribing

  return (
    <Box sx={{ height: '100vh', display: 'flex', flexDirection: 'column', bgcolor: '#f5f5f5' }}>
      <AppBar position="static" sx={{ bgcolor: '#1976d2' }}>
        <Toolbar>
          <SmartToyIcon sx={{ mr: 2 }} />
          <Typography variant="h6" sx={{ flexGrow: 1 }}>
            Qwen3-8B Voice Bot
          </Typography>

          {/* Connection status */}
          <Tooltip title={ws.isConnected ? "Connected" : "Disconnected"}>
            <IconButton color="inherit" size="small" sx={{ mr: 1 }}>
              {ws.isConnected ? <WifiIcon /> : <WifiOffIcon />}
            </IconButton>
          </Tooltip>

          {/* VAD mode toggle */}
          <Tooltip title={useVADMode ? "Auto-detect speech (VAD)" : "Push-to-talk"}>
            <Chip
              label={useVADMode ? "VAD" : "PTT"}
              size="small"
              onClick={() => setUseVADMode(!useVADMode)}
              sx={{ mr: 1, bgcolor: 'rgba(255,255,255,0.2)', color: 'white' }}
            />
          </Tooltip>

          {/* Voice selector */}
          {availableVoices.length > 0 && (
            <FormControl size="small" sx={{ minWidth: 100, mr: 2 }}>
              <Select
                value={selectedVoice}
                onChange={(e) => setSelectedVoice(e.target.value)}
                sx={{ color: 'white', '.MuiSelect-icon': { color: 'white' } }}
              >
                {availableVoices.slice(0, 10).map(voice => (
                  <MenuItem key={voice} value={voice}>
                    {voice}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          )}

          {/* Voice output toggle */}
          <Tooltip title={enableVoiceOutput ? "Voice output on" : "Voice output off"}>
            <IconButton
              color="inherit"
              onClick={() => setEnableVoiceOutput(!enableVoiceOutput)}
              sx={{ mr: 1 }}
            >
              {enableVoiceOutput ? <VolumeUpIcon /> : <VolumeOffIcon />}
            </IconButton>
          </Tooltip>

          {/* Thinking toggle */}
          <FormControlLabel
            control={
              <Switch
                checked={enableThinking}
                onChange={(e) => setEnableThinking(e.target.checked)}
                color="default"
                sx={{ '& .MuiSwitch-thumb': { bgcolor: 'white' } }}
              />
            }
            label={
              <Box sx={{ display: 'flex', alignItems: 'center', color: 'white' }}>
                <PsychologyIcon sx={{ mr: 0.5, fontSize: 20 }} />
                <Typography variant="body2">Thinking</Typography>
              </Box>
            }
          />
        </Toolbar>
      </AppBar>

      <Container maxWidth="md" sx={{ flex: 1, overflow: 'hidden', py: 2, display: 'flex', flexDirection: 'column' }}>
        <Paper
          elevation={3}
          sx={{
            flex: 1,
            overflow: 'auto',
            p: 2,
            mb: 2,
            bgcolor: 'white',
            borderRadius: 2
          }}
        >
          {messages.length === 0 && !streamingContent && (
            <Box sx={{ textAlign: 'center', color: 'text.secondary', mt: 4 }}>
              <SmartToyIcon sx={{ fontSize: 64, mb: 2, opacity: 0.5 }} />
              <Typography variant="h6">Real-Time Voice Bot</Typography>
              <Typography variant="body2">
                {useVADMode
                  ? "Click the microphone to enable auto-listening, then just speak"
                  : "Hold the microphone button to record"}
              </Typography>
              {!ws.isConnected && (
                <Typography variant="body2" color="error" sx={{ mt: 1 }}>
                  Connecting to server...
                </Typography>
              )}
            </Box>
          )}

          {messages.map((msg, index) => (
            <Box
              key={index}
              sx={{
                display: 'flex',
                justifyContent: msg.role === 'user' ? 'flex-end' : 'flex-start',
                mb: 2
              }}
            >
              <Box sx={{ display: 'flex', maxWidth: '80%', flexDirection: msg.role === 'user' ? 'row-reverse' : 'row' }}>
                <Avatar
                  sx={{
                    bgcolor: msg.role === 'user' ? '#1976d2' : '#4caf50',
                    mx: 1,
                    width: 36,
                    height: 36
                  }}
                >
                  {msg.role === 'user' ? <PersonIcon /> : <SmartToyIcon />}
                </Avatar>
                <Box>
                  {msg.thinking && (
                    <Paper
                      sx={{
                        p: 1,
                        mb: 1,
                        bgcolor: '#fff3e0',
                        borderRadius: 2,
                        cursor: 'pointer'
                      }}
                      onClick={() => toggleThinking(index)}
                    >
                      <Box sx={{ display: 'flex', alignItems: 'center', color: '#e65100' }}>
                        <PsychologyIcon sx={{ fontSize: 18, mr: 0.5 }} />
                        <Typography variant="caption" fontWeight="bold">
                          Thinking {expandedThinking[index] ? '(collapse)' : '(expand)'}
                        </Typography>
                      </Box>
                      <Collapse in={expandedThinking[index]}>
                        <Typography
                          variant="body2"
                          sx={{ mt: 1, whiteSpace: 'pre-wrap', color: '#5d4037' }}
                        >
                          {msg.thinking}
                        </Typography>
                      </Collapse>
                    </Paper>
                  )}
                  <Paper
                    sx={{
                      p: 2,
                      bgcolor: msg.role === 'user' ? '#1976d2' : msg.error ? '#ffebee' : '#e8f5e9',
                      color: msg.role === 'user' ? 'white' : msg.error ? '#c62828' : 'inherit',
                      borderRadius: 2,
                      borderTopRightRadius: msg.role === 'user' ? 0 : 16,
                      borderTopLeftRadius: msg.role === 'user' ? 16 : 0,
                    }}
                  >
                    <Typography variant="body1" sx={{ whiteSpace: 'pre-wrap' }}>
                      {msg.content}
                    </Typography>
                  </Paper>
                </Box>
              </Box>
            </Box>
          ))}

          {/* Streaming response */}
          {(streamingContent || streamingThinking || isLoading) && (
            <Box sx={{ display: 'flex', mb: 2 }}>
              <Box sx={{ display: 'flex', maxWidth: '80%' }}>
                <Avatar sx={{ bgcolor: '#4caf50', mx: 1, width: 36, height: 36 }}>
                  <SmartToyIcon />
                </Avatar>
                <Box>
                  {streamingThinking && (
                    <Paper sx={{ p: 1, mb: 1, bgcolor: '#fff3e0', borderRadius: 2 }}>
                      <Box sx={{ display: 'flex', alignItems: 'center', color: '#e65100' }}>
                        <PsychologyIcon sx={{ fontSize: 18, mr: 0.5 }} />
                        <Typography variant="caption" fontWeight="bold">Thinking...</Typography>
                      </Box>
                      <Typography variant="body2" sx={{ mt: 1, whiteSpace: 'pre-wrap', color: '#5d4037' }}>
                        {streamingThinking}
                      </Typography>
                    </Paper>
                  )}
                  <Paper
                    sx={{
                      p: 2,
                      bgcolor: '#e8f5e9',
                      borderRadius: 2,
                      borderTopLeftRadius: 0,
                      minWidth: 60
                    }}
                  >
                    {streamingContent ? (
                      <Typography variant="body1" sx={{ whiteSpace: 'pre-wrap' }}>
                        {streamingContent}
                        <Box
                          component="span"
                          sx={{
                            display: 'inline-block',
                            width: 8,
                            height: 16,
                            bgcolor: '#4caf50',
                            ml: 0.5,
                            animation: 'blink 1s infinite',
                            '@keyframes blink': {
                              '0%, 50%': { opacity: 1 },
                              '51%, 100%': { opacity: 0 }
                            }
                          }}
                        />
                      </Typography>
                    ) : isTranscribing ? (
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <CircularProgress size={20} />
                        <Typography variant="body2">Transcribing...</Typography>
                      </Box>
                    ) : (
                      <CircularProgress size={20} />
                    )}
                  </Paper>
                </Box>
              </Box>
            </Box>
          )}

          <div ref={messagesEndRef} />
        </Paper>

        <Paper elevation={3} sx={{ p: 2, borderRadius: 2 }}>
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center' }}>
            {/* Microphone button */}
            <Tooltip title={
              useVADMode
                ? (isListening ? "Stop listening" : "Start listening (auto-detect speech)")
                : (isRecording ? "Stop recording" : "Hold to record")
            }>
              <span>
                <IconButton
                  onClick={handleMicClick}
                  disabled={isLoading || !ws.isConnected}
                  sx={{
                    bgcolor: isRecording ? '#f44336' : isListening ? '#4caf50' : '#1976d2',
                    color: 'white',
                    '&:hover': {
                      bgcolor: isRecording ? '#d32f2f' : isListening ? '#388e3c' : '#1565c0'
                    },
                    '&:disabled': { bgcolor: '#e0e0e0' },
                    width: 56,
                    height: 56,
                    animation: isRecording ? 'pulse 1.5s infinite' : 'none',
                    '@keyframes pulse': {
                      '0%': { boxShadow: '0 0 0 0 rgba(244, 67, 54, 0.7)' },
                      '70%': { boxShadow: '0 0 0 10px rgba(244, 67, 54, 0)' },
                      '100%': { boxShadow: '0 0 0 0 rgba(244, 67, 54, 0)' }
                    }
                  }}
                >
                  {isTranscribing ? (
                    <CircularProgress size={24} color="inherit" />
                  ) : isRecording ? (
                    <MicOffIcon />
                  ) : isListening ? (
                    <MicIcon />
                  ) : (
                    <MicIcon />
                  )}
                </IconButton>
              </span>
            </Tooltip>

            {/* Text input */}
            <TextField
              fullWidth
              multiline
              maxRows={4}
              placeholder={
                isRecording
                  ? "Listening..."
                  : isListening
                    ? "Speak now (or type)..."
                    : "Type or click mic to speak..."
              }
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyPress={handleKeyPress}
              disabled={isLoading || isRecording}
              sx={{
                '& .MuiOutlinedInput-root': {
                  borderRadius: 2
                }
              }}
            />

            {/* Stop/Interrupt button (when playing) */}
            {audioPlayer.isPlaying && (
              <Tooltip title="Stop speaking">
                <IconButton
                  onClick={handleInterrupt}
                  sx={{
                    bgcolor: '#ff9800',
                    color: 'white',
                    '&:hover': { bgcolor: '#f57c00' },
                    width: 48,
                    height: 48
                  }}
                >
                  <StopIcon />
                </IconButton>
              </Tooltip>
            )}

            {/* Speaking indicator */}
            {audioPlayer.isPlaying && (
              <Tooltip title="Speaking...">
                <VolumeUpIcon
                  sx={{
                    color: '#4caf50',
                    animation: 'pulse 1s infinite',
                    '@keyframes pulse': {
                      '0%, 100%': { opacity: 1 },
                      '50%': { opacity: 0.5 }
                    }
                  }}
                />
              </Tooltip>
            )}

            {/* Send button */}
            <IconButton
              color="primary"
              onClick={handleSendMessage}
              disabled={!input.trim() || isLoading || isRecording}
              sx={{
                bgcolor: '#1976d2',
                color: 'white',
                '&:hover': { bgcolor: '#1565c0' },
                '&:disabled': { bgcolor: '#e0e0e0' },
                width: 56,
                height: 56
              }}
            >
              <SendIcon />
            </IconButton>
          </Box>

          {/* Status bar */}
          <Box sx={{ display: 'flex', justifyContent: 'center', mt: 1, gap: 2 }}>
            {isListening && !isRecording && (
              <Typography variant="caption" color="success.main">
                Listening for speech...
              </Typography>
            )}
            {isRecording && (
              <Typography variant="caption" color="error.main">
                Recording...
              </Typography>
            )}
          </Box>
        </Paper>
      </Container>
    </Box>
  )
}

export default App
