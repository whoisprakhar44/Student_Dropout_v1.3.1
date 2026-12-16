import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { Send, Mic, MicOff, Square, Plus, Database, Check, X } from 'lucide-react';
import { useSpeechRecognition } from '../hooks/useSpeechRecognition';
import { useSuggestions } from '../hooks/useSuggestions';
import { useChatbot } from '../hooks/useChatbot';
import { CHAT_LAYERS, DEFAULT_DEPARTMENT, SCHEMA_DEPARTMENTS } from '../constants/chatbotConstants';
import ChatSuggestions from './ChatSuggestions';

export const ChatInput = ({ onSend, disabled = false, suggestionLayout, suggestionsDisabled: propSuggestionsDisabled }) => {
  let chatbotCtx = null;
  try {
    chatbotCtx = useChatbot();
  } catch {
    // Graceful fallback if rendered outside provider
  }

  const [isSchemaMenuOpen, setIsSchemaMenuOpen] = useState(false);
  const [hoveredDept, setHoveredDept] = useState(null);
  const schemaPickerRef = useRef(null);

  const activeLayer = chatbotCtx?.activeLayer || CHAT_LAYERS.CURATED;
  const isSchemaMode = activeLayer === CHAT_LAYERS.SCHEMA;
  const activeDepartments = chatbotCtx?.activeDepartments || (chatbotCtx?.activeDepartment ? [chatbotCtx.activeDepartment] : [DEFAULT_DEPARTMENT]);
  const toggleDepartment = chatbotCtx?.toggleDepartment;
  const selectAllDepartments = chatbotCtx?.selectAllDepartments;
  const selectSingleDepartment = chatbotCtx?.selectSingleDepartment;
  const availableSchemaDepts = chatbotCtx?.SCHEMA_DEPARTMENTS || SCHEMA_DEPARTMENTS;

  const selectedDeptObjects = useMemo(() => {
    return activeDepartments
      .map((id) => availableSchemaDepts.find((x) => x.id === id))
      .filter(Boolean);
  }, [activeDepartments, availableSchemaDepts]);

  const triggerLabel = useMemo(() => {
    if (activeDepartments.length === 1) {
      const d = availableSchemaDepts.find((x) => x.id === activeDepartments[0]);
      return d?.name || 'School Education';
    }
    if (activeDepartments.length === 2) {
      const d1 = availableSchemaDepts.find((x) => x.id === activeDepartments[0])?.shortName || activeDepartments[0];
      const d2 = availableSchemaDepts.find((x) => x.id === activeDepartments[1])?.shortName || activeDepartments[1];
      return `${d1}, ${d2}`;
    }
    if (activeDepartments.length === availableSchemaDepts.length) {
      return 'All Departments';
    }
    return `${activeDepartments.length} Departments`;
  }, [activeDepartments, availableSchemaDepts]);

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

      {/* Selected Schema Departments Capsules / Bubbles (Modern AI Tool Pills) */}
      {isSchemaMode && selectedDeptObjects.length > 0 && (
        <div className="cb-schema-capsules-bar" role="toolbar" aria-label="Active Schema Datasets">
          <div className="cb-schema-capsules-scroll">
            {selectedDeptObjects.map((dept) => {
              const deptColor = dept.color || '#8b5cf6';
              return (
                <div
                  key={dept.id}
                  className="cb-schema-capsule"
                  style={{
                    '--capsule-color': deptColor,
                  }}
                  title={dept.description || dept.name}
                >
                  <span className="cb-schema-capsule-dot" style={{ backgroundColor: deptColor }} />
                  <Database size={11} className="cb-schema-capsule-icon" />
                  <span className="cb-schema-capsule-name">{dept.shortName || dept.name}</span>
                  {dept.badge && (
                    <span className={`cb-schema-badge cb-capsule-badge ${dept.id || 'pension'}`}>
                      {dept.badge}
                    </span>
                  )}
                  <button
                    type="button"
                    className="cb-schema-capsule-remove"
                    onClick={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      if (toggleDepartment) {
                        toggleDepartment(dept.id);
                      }
                    }}
                    title={`Remove ${dept.name}`}
                    aria-label={`Remove ${dept.name}`}
                  >
                    <X size={11} strokeWidth={2.4} />
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="cb-input-container">
        {/* Schema Dataset Selector (ONLY + button) */}
        {isSchemaMode && (
          <div className="cb-schema-picker-anchor" ref={schemaPickerRef}>
            <button
              type="button"
              className={`cb-schema-picker-trigger cb-schema-plus-only ${isSchemaMenuOpen ? 'active' : ''}`}
              onClick={() => setIsSchemaMenuOpen(prev => !prev)}
              title={isSchemaMenuOpen ? 'Close dataset options' : `Select schema datasets (${activeDepartments.length} active)`}
              aria-label="Select schema datasets"
            >
              <Plus size={18} className={`cb-schema-plus-icon ${isSchemaMenuOpen ? 'rotated' : ''}`} />
            </button>

            {isSchemaMenuOpen && (
              <div className="cb-schema-popover" role="dialog" aria-label="Available Schema Datasets">
                <div className="cb-schema-popover-header">
                  <div className="cb-schema-popover-top-row">
                    <div className="cb-schema-popover-title">
                      Schema Datasets ({activeDepartments.length} / {availableSchemaDepts.length})
                    </div>
                    <div className="cb-schema-popover-actions">
                      <button
                        type="button"
                        className="cb-schema-action-btn"
                        onClick={() => selectAllDepartments?.()}
                        title="Select all departments"
                      >
                        All
                      </button>
                      <button
                        type="button"
                        className="cb-schema-action-btn"
                        onClick={() => selectSingleDepartment?.(DEFAULT_DEPARTMENT)}
                        title="Reset to default dataset (NTR Pension)"
                      >
                        Reset
                      </button>
                    </div>
                  </div>
                  <div className="cb-schema-popover-sub">Strict isolation: only checked datasets are queried</div>
                </div>
                <div className="cb-schema-popover-list">
                  {availableSchemaDepts.map((dept) => {
                    const isSelected = activeDepartments.includes(dept.id);
                    return (
                      <button
                        key={dept.id}
                        type="button"
                        className={`cb-schema-popover-item ${isSelected ? 'selected' : ''}`}
                        title={dept.description || dept.name}
                        onMouseEnter={() => setHoveredDept(dept)}
                        onMouseLeave={() => setHoveredDept(null)}
                        onClick={() => {
                          if (toggleDepartment) {
                            toggleDepartment(dept.id);
                          }
                        }}
                      >
                        <div
                          className="cb-schema-popover-item-icon"
                          style={{
                            backgroundColor: dept.color ? `${dept.color}1a` : undefined,
                            color: dept.color || undefined,
                          }}
                        >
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
                        </div>
                        <div className={`cb-schema-popover-check ${isSelected ? 'checked' : 'unchecked'}`}>
                          {isSelected && <Check size={14} strokeWidth={2.5} />}
                        </div>
                      </button>
                    );
                  })}
                </div>
                {hoveredDept && hoveredDept.description && (
                  <div className="cb-schema-popover-hover-detail">
                    <span className="cb-schema-hover-name">{hoveredDept.name}:</span> {hoveredDept.description}
                  </div>
                )}
                <div className="cb-schema-popover-footer">
                  <span className="cb-schema-footer-note">Unselected datasets are strictly excluded</span>
                  <button
                    type="button"
                    className="cb-schema-done-btn"
                    onClick={() => setIsSchemaMenuOpen(false)}
                  >
                    Done
                  </button>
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

