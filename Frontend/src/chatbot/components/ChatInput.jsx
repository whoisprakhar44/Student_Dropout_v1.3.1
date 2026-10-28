import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Send, Mic, MicOff, Square, Plus, Database, Check } from 'lucide-react';
import { useSpeechRecognition } from '../hooks/useSpeechRecognition';
import { useSuggestions } from '../hooks/useSuggestions';
import { useChatbot } from '../hooks/useChatbot';
import { CHAT_LAYERS, SCHEMA_DEPARTMENTS } from '../constants/chatbotConstants';
import ChatSuggestions from './ChatSuggestions';

export const ChatInput = ({ onSend, disabled = false, suggestionLayout, suggestionsDisabled: propSuggestionsDisabled }) => {
  let chatbotCtx = null;
  try {
    chatbotCtx = useChatbot();
  } catch {
    // Graceful fallback if rendered outside provider
  }

  const [isSchemaMenuOpen, setIsSchemaMenuOpen] = useState(false);
  const schemaPickerRef = useRef(null);

  const activeLayer = chatbotCtx?.activeLayer || CHAT_LAYERS.CURATED;
  const isSchemaMode = activeLayer === CHAT_LAYERS.SCHEMA;
  const activeDepartment = chatbotCtx?.activeDepartment || 'pension';
  const setActiveDepartment = chatbotCtx?.setActiveDepartment;
  const availableSchemaDepts = chatbotCtx?.SCHEMA_DEPARTMENTS || SCHEMA_DEPARTMENTS;
  const activeDeptObj = availableSchemaDepts.find((d) => d.id === activeDepartment) || availableSchemaDepts[0];

  useEffect(() => {
    const handleOutsideClick = (e) => {
      if (schemaPickerRef.current && !schemaPickerRef.current.contains(e.target)) {
        setIsSchemaMenuOpen(false);
      }
    };
    if (isSchemaMenuOpen) {
      document.addEventListener('mousedown', handleOutsideClick);
    }
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick);
    };
  }, [isSchemaMenuOpen]);

  const isQueryRunning = chatbotCtx?.isLoading ?? false;
  const cancelCurrentRequest = chatbotCtx?.cancelCurrentRequest;

  const handleStop = (e) => {
    e?.preventDefault();
    if (cancelCurrentRequest) {
      cancelCurrentRequest();
    }
  };

  const [localText, setLocalText] = useState('');
  const text = chatbotCtx?.inputText !== undefined ? chatbotCtx.inputText : localText;
  const setText = chatbotCtx?.setInputText || setLocalText;

  const textareaRef = useRef(null);
  const baseTextRef = useRef('');

  // Auto-resize textarea on mount and when text exists/changes
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      if (text) {
        textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 140)}px`;
      }
    }
  }, [text]);

  const effectiveSuggestionsDisabled = typeof propSuggestionsDisabled === 'boolean'
    ? propSuggestionsDisabled
    : (chatbotCtx?.suggestionsDisabled ?? false);

  const {
    suggestions,
    layout: defaultLayout,
    isScoring,
    isDisabled: isSuggestionsDisabled,
    toggleDisabled: localToggleDisabled,
    hideSuggestions,
  } = useSuggestions(text, effectiveSuggestionsDisabled);

  const activeLayout = suggestionLayout || chatbotCtx?.suggestionLayout || defaultLayout;

  const handleToggleDisabled = useCallback(() => {
    if (chatbotCtx?.setSuggestionsDisabled) {
      chatbotCtx.setSuggestionsDisabled(!effectiveSuggestionsDisabled);
    } else {
      localToggleDisabled();
    }
  }, [chatbotCtx, effectiveSuggestionsDisabled, localToggleDisabled]);

  const {
    isListening,
    transcript,
    isSupported: isSpeechSupported,
    startListening,
    stopListening,
    resetTranscript
  } = useSpeechRecognition();

  // Populate accumulated transcript accurately without duplicating words
  useEffect(() => {
    if (isListening && transcript) {
      const base = baseTextRef.current;
      const prefix = base ? (base.endsWith(' ') ? base : base + ' ') : '';
      setText(prefix + transcript);
    }
  }, [transcript, isListening]);

  const handleTextChange = (e) => {
    setText(e.target.value);
  };

  const handleKeyDown = (e) => {
    // Enter sends message, Shift+Enter adds newline
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!isQueryRunning) {
        handleSubmit();
      }
    }
  };

  const handleSubmit = (overrideText) => {
    const messageToSend = typeof overrideText === 'string' ? overrideText : text;
    const trimmed = messageToSend.trim();
    if (!trimmed || disabled || isQueryRunning) return;

    if (isListening) {
      stopListening();
    }

    onSend(trimmed);
    setText('');
    baseTextRef.current = '';
    resetTranscript();
    hideSuggestions();

    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleMicClick = () => {
    if (!isSpeechSupported) return;

    if (isListening) {
      stopListening();
    } else {
      baseTextRef.current = text;
      resetTranscript();
      startListening();
    }
  };

  // Handle suggestion chip click: fills textarea & allows user to edit
  const handleSelectSuggestion = useCallback((suggestionText) => {
    setText(suggestionText);
    hideSuggestions();
    if (textareaRef.current) {
      textareaRef.current.focus();
      // Auto resize height
      setTimeout(() => {
        if (textareaRef.current) {
          textareaRef.current.style.height = 'auto';
          textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 140)}px`;
        }
      }, 0);
    }
  }, [hideSuggestions]);

  // Handle direct send from suggestion chip
  const handleSendSuggestionDirectly = useCallback((suggestionText) => {
    handleSubmit(suggestionText);
  }, [handleSubmit]);

  const isUserActive = chatbotCtx?.isUserActive ?? true;
  const canAccessChatbot = chatbotCtx?.canAccessChatbot ?? true;
  const isChatDisabledBySecurity = chatbotCtx?.isChatDisabledBySecurity ?? false;
  const isInputDisabled = disabled || isQueryRunning || !isUserActive || !canAccessChatbot || isChatDisabledBySecurity;

  const getPlaceholder = () => {
    if (!isUserActive) return '🔒 Account suspended by administrator. Access restricted.';
    if (!canAccessChatbot) return '🔒 Chatbot access privilege is not granted.';
    if (isChatDisabledBySecurity) return '🔒 Chat disabled: Developer tools security violation detected.';
    if (isListening) return 'Listening to speech...';
    if (isQueryRunning) return 'Processing query...';
    return 'Type a message...';
  };

  return (
    <div className="cb-input-wrapper-container">
      {/* Suggestions Bubble Carousel / Stack above input bar */}
      <ChatSuggestions
        suggestions={suggestions}
        layout={activeLayout}
        isScoring={isScoring}
        onSelect={handleSelectSuggestion}
        onSend={handleSendSuggestionDirectly}
        onDismiss={hideSuggestions}
        onToggleDisabled={handleToggleDisabled}
      />

      <div className="cb-input-container">
        {/* Schema Dataset Selector (+ button) */}
        {isSchemaMode && (
          <div className="cb-schema-picker-anchor" ref={schemaPickerRef}>
            <button
              type="button"
              className={`cb-schema-picker-trigger ${isSchemaMenuOpen ? 'active' : ''}`}
              onClick={() => setIsSchemaMenuOpen(prev => !prev)}
              title={`Schema Dataset: ${activeDeptObj?.name || 'Pension'}`}
              aria-label="Select schema dataset"
            >
              <Plus size={16} className={`cb-schema-plus-icon ${isSchemaMenuOpen ? 'rotated' : ''}`} />
              <span className="cb-schema-picker-label">{activeDeptObj?.name || 'Pension'}</span>
            </button>

            {isSchemaMenuOpen && (
              <div className="cb-schema-popover" role="dialog" aria-label="Available Schema Datasets">
                <div className="cb-schema-popover-header">
                  <div className="cb-schema-popover-title">Schema Datasets</div>
                  <div className="cb-schema-popover-sub">Select dataset for natural-language SQL queries</div>
                </div>
                <div className="cb-schema-popover-list">
                  {availableSchemaDepts.map((dept) => {
                    const isSelected = activeDepartment === dept.id;
                    return (
                      <button
                        key={dept.id}
                        type="button"
                        className={`cb-schema-popover-item ${isSelected ? 'selected' : ''}`}
                        onClick={() => {
                          if (setActiveDepartment) {
                            setActiveDepartment(dept.id);
                          }
                          setIsSchemaMenuOpen(false);
                        }}
                      >
                        <div className="cb-schema-popover-item-icon">
                          <Database size={15} />
                        </div>
                        <div className="cb-schema-popover-item-info">
                          <div className="cb-schema-popover-item-title-row">
                            <span className="cb-schema-popover-item-name">{dept.name}</span>
                            {dept.badge && (
                              <span className={`cb-schema-badge ${dept.id || 'pension'}`}>
                                {dept.badge}
                              </span>
                            )}
                          </div>
                          {dept.description && (
                            <span className="cb-schema-popover-item-desc">{dept.description}</span>
                          )}
                        </div>
                        {isSelected && (
                          <div className="cb-schema-popover-check">
                            <Check size={14} strokeWidth={2.5} />
                          </div>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}

        <div className="cb-textarea-wrapper">
          <textarea
            ref={textareaRef}
            className="cb-textarea"
            value={text}
            onChange={handleTextChange}
            onKeyDown={handleKeyDown}
            placeholder={getPlaceholder()}
            disabled={isInputDisabled}
            rows={1}
            aria-label="Chat input field"
          />

          {/* Render mic button ONLY if browser supports Web Speech API */}
          {isSpeechSupported && !isQueryRunning && (
            <button
              type="button"
              className={`cb-mic-btn ${isListening ? 'active' : ''}`}
              onClick={handleMicClick}
              disabled={disabled || isQueryRunning}
              aria-label={isListening ? 'Stop voice recording' : 'Start voice dictation'}
              title={isListening ? 'Listening... Click to stop' : 'Click to speak'}
            >
              {isListening ? <MicOff size={22} /> : <Mic size={22} />}
            </button>
          )}
        </div>

        {isQueryRunning ? (
          <button
            type="button"
            className="cb-send-btn stop"
            onClick={handleStop}
            aria-label="Stop query"
            title="Stop generating"
          >
            <Square size={14} fill="currentColor" />
          </button>
        ) : (
          <button
            type="button"
            className="cb-send-btn"
            onClick={() => handleSubmit()}
            disabled={disabled || !text.trim()}
            aria-label="Send message"
            title="Send Message"
          >
            <Send size={18} />
          </button>
        )}
      </div>
    </div>
  );
};

export default ChatInput;

