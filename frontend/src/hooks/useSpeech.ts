import * as React from 'react';
import type { LanguageCode } from '@/types/api';

interface BrowserSpeechRecognitionAlternative {
  transcript: string;
  confidence: number;
}

interface BrowserSpeechRecognitionResult {
  isFinal: boolean;
  [index: number]: BrowserSpeechRecognitionAlternative;
}

interface BrowserSpeechRecognitionEvent {
  results: ArrayLike<BrowserSpeechRecognitionResult>;
}

interface BrowserSpeechRecognitionErrorEvent {
  error: string;
}

interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  continuous: boolean;
  onresult: ((ev: BrowserSpeechRecognitionEvent) => void) | null;
  onerror: ((ev: BrowserSpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechRecognitionCtor = new () => BrowserSpeechRecognition;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

function languageToBcp47(lang: LanguageCode | string): string {
  if (lang === 'hi') return 'hi-IN';
  if (lang === 'hinglish') return 'en-IN';
  return 'en-IN';
}

export function useSpeech(language: LanguageCode) {
  const ttsSupported = typeof window !== 'undefined' && 'speechSynthesis' in window;
  const sttSupported = React.useMemo(() => getSpeechRecognitionCtor() !== null, []);

  const [ttsEnabled, setTtsEnabled] = React.useState(false);
  const [speaking, setSpeaking] = React.useState(false);
  const [listening, setListening] = React.useState(false);
  const [speechError, setSpeechError] = React.useState<string | null>(null);
  const recognitionRef = React.useRef<BrowserSpeechRecognition | null>(null);

  const stopSpeaking = React.useCallback(() => {
    if (!ttsSupported) return;
    window.speechSynthesis.cancel();
    setSpeaking(false);
  }, [ttsSupported]);

  const speak = React.useCallback(
    (text: string, overrideLang?: LanguageCode | string) => {
      if (!ttsSupported) {
        setSpeechError('Text-to-Speech is not supported in this browser.');
        return;
      }
      if (!text.trim()) return;
      try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(text);
        const targetLang = languageToBcp47(overrideLang ?? language);
        utterance.lang = targetLang;
        utterance.rate = 0.98;
        const voices = window.speechSynthesis.getVoices();
        const matched =
          voices.find((v) => v.lang.toLowerCase() === targetLang.toLowerCase()) ||
          voices.find((v) => v.lang.toLowerCase().startsWith(targetLang.slice(0, 2).toLowerCase()));
        if (matched) utterance.voice = matched;
        utterance.onstart = () => setSpeaking(true);
        utterance.onend = () => setSpeaking(false);
        utterance.onerror = () => {
          setSpeaking(false);
          setSpeechError('Browser TTS playback failed — read text transcript instead.');
        };
        setSpeechError(null);
        window.speechSynthesis.speak(utterance);
      } catch {
        setSpeaking(false);
        setSpeechError('Browser TTS is unavailable on this device.');
      }
    },
    [language, ttsSupported]
  );

  const stopListening = React.useCallback(() => {
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    setListening(false);
  }, []);

  const startListening = React.useCallback(
    (onTranscript: (text: string) => void) => {
      const Ctor = getSpeechRecognitionCtor();
      if (!Ctor) {
        setSpeechError('Microphone Speech-to-Text is not supported in this browser. Use text or DTMF instead.');
        return;
      }
      try {
        stopListening();
        const rec = new Ctor();
        rec.lang = languageToBcp47(language);
        rec.interimResults = false;
        rec.maxAlternatives = 1;
        rec.continuous = false;

        rec.onresult = (event) => {
          const transcriptParts: string[] = [];
          for (let i = 0; i < event.results.length; i++) {
            const res = event.results[i];
            if (res && res[0]?.transcript) {
              transcriptParts.push(res[0].transcript);
            }
          }
          const finalText = transcriptParts.join(' ').trim();
          if (finalText) {
            onTranscript(finalText);
          }
        };

        rec.onerror = (event) => {
          setListening(false);
          if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
            setSpeechError('Microphone permission denied. You can continue using text or DTMF input.');
          } else if (event.error === 'no-speech') {
            setSpeechError('No speech detected. Try again or type your message.');
          } else {
            setSpeechError(`Speech recognition error: ${event.error}. Fallback to text input.`);
          }
        };

        rec.onend = () => {
          setListening(false);
          recognitionRef.current = null;
        };

        setSpeechError(null);
        recognitionRef.current = rec;
        rec.start();
        setListening(true);
      } catch {
        setListening(false);
        setSpeechError('Could not access microphone. Use text or DTMF input instead.');
      }
    },
    [language, stopListening]
  );

  React.useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      if (ttsSupported) window.speechSynthesis.cancel();
    };
  }, [ttsSupported]);

  return {
    ttsSupported,
    sttSupported,
    ttsEnabled,
    setTtsEnabled,
    speaking,
    listening,
    speechError,
    setSpeechError,
    speak,
    stopSpeaking,
    startListening,
    stopListening,
  };
}
