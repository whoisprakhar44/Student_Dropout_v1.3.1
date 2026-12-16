import React from 'react';
import { Sparkles, ArrowUpRight, Compass, Database, ShieldCheck, TableProperties, Network, Binary, Car, ShoppingBag, Landmark, GraduationCap } from 'lucide-react';
import {
  WELCOME_FAQ_QUESTIONS,
  WELCOME_SCHEMA_FAQ_QUESTIONS,
  WELCOME_PENSION_SCHEMA_FAQ_QUESTIONS,
  WELCOME_TRANSPORT_SCHEMA_FAQ_QUESTIONS,
  WELCOME_CIVIL_SUPPLIES_SCHEMA_FAQ_QUESTIONS,
  WELCOME_GSWS_SCHEMA_FAQ_QUESTIONS,
  WELCOME_STUDENT_DROPOUT_SCHEMA_FAQ_QUESTIONS,
  CHAT_LAYERS,
} from '../constants/chatbotConstants';
import { useChatbot } from '../hooks/useChatbot';

/**
 * WelcomeScreen Component
 * 
 * Displayed in the center of the chat screen when a new conversation is started.
 * Disappears automatically as soon as the user sends a message.
 * Adapts dynamically based on active conversation layer (Curated vs Schema).
 */
export const WelcomeScreen = ({ onSend, onSelect }) => {
  const { activeLayer, activeDepartment, userDisplayName } = useChatbot();
  const isSchemaMode = activeLayer === CHAT_LAYERS.SCHEMA;

  const handleQueryClick = (question) => {
    if (onSend) {
      onSend(question);
    } else if (onSelect) {
      onSelect(question);
    }
  };

  const isMultiSchemaMode = isSchemaMode && String(activeDepartment || '').includes(',');
  const isPensionMode = isSchemaMode && !isMultiSchemaMode && (activeDepartment?.includes('pension'));
  const isTransportMode = isSchemaMode && !isMultiSchemaMode && (activeDepartment?.includes('transport'));
  const isCivilSuppliesMode = isSchemaMode && !isMultiSchemaMode && (activeDepartment?.includes('civil_supplies'));
  const isGswsMode = isSchemaMode && !isMultiSchemaMode && (activeDepartment?.includes('gsws'));
  const isStudentDropoutMode = isSchemaMode && !isMultiSchemaMode && (activeDepartment?.includes('student_dropout_usecase'));
  const currentQuestions = isTransportMode
    ? WELCOME_TRANSPORT_SCHEMA_FAQ_QUESTIONS
    : (isCivilSuppliesMode
      ? WELCOME_CIVIL_SUPPLIES_SCHEMA_FAQ_QUESTIONS
      : (isGswsMode
        ? WELCOME_GSWS_SCHEMA_FAQ_QUESTIONS
        : (isStudentDropoutMode
          ? WELCOME_STUDENT_DROPOUT_SCHEMA_FAQ_QUESTIONS
          : (isPensionMode
            ? WELCOME_PENSION_SCHEMA_FAQ_QUESTIONS
            : (isSchemaMode ? WELCOME_SCHEMA_FAQ_QUESTIONS : WELCOME_FAQ_QUESTIONS)))));
  // Duplicate list to create a seamless infinite marquee loop
  const marqueeItems = [...currentQuestions, ...currentQuestions];

  return (
    <div className={`cb-welcome-screen ${isSchemaMode ? 'schema-welcome' : ''}`} role="region" aria-label="Welcome screen">
      {/* Background ambient glowing orbs */}
      <div className="cb-welcome-ambient-glow" aria-hidden="true" />
      <div className="cb-welcome-ambient-glow-secondary" aria-hidden="true" />

      <div className="cb-welcome-content">
        {/* Animated Bot Centerpiece */}
        <div className="cb-welcome-bot-container">
          <div className="cb-welcome-radar-ring ring-1" />
          <div className="cb-welcome-radar-ring ring-2" />
          <div className="cb-welcome-radar-ring ring-3" />

          <div className="cb-welcome-bot-circle">
            <svg
              className="cb-welcome-bot-svg"
              xmlns="http://www.w3.org/2000/svg"
              viewBox="0 0 64 64"
              width="54"
              height="54"
            >
              <defs>
                <linearGradient id="botGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor={isSchemaMode ? '#c084fc' : '#38bdf8'} />
                  <stop offset="50%" stopColor={isSchemaMode ? '#9333ea' : '#0284c7'} />
                  <stop offset="100%" stopColor={isSchemaMode ? '#3b0764' : '#0b2545'} />
                </linearGradient>
                <filter id="glowFilter" x="-20%" y="-20%" width="140%" height="140%">
                  <feGaussianBlur stdDeviation="2" result="blur" />
                  <feComposite in="SourceGraphic" in2="blur" operator="over" />
                </filter>
              </defs>

              {/* Antenna */}
              <circle cx="32" cy="8" r="3.5" fill={isSchemaMode ? '#c084fc' : '#38bdf8'} filter="url(#glowFilter)" className="cb-bot-antenna-beacon" />
              <line x1="32" y1="11" x2="32" y2="18" stroke={isSchemaMode ? '#a855f7' : '#60a5fa'} strokeWidth="2.5" strokeLinecap="round" />

              {/* Head Shell */}
              <rect x="13" y="18" width="38" height="30" rx="15" fill="url(#botGrad)" stroke={isSchemaMode ? '#a855f7' : '#60a5fa'} strokeWidth="1.5" />

              {/* Ear Pods */}
              <rect x="8" y="27" width="5" height="12" rx="2.5" fill={isSchemaMode ? '#9333ea' : '#0284c7'} />
              <rect x="51" y="27" width="5" height="12" rx="2.5" fill={isSchemaMode ? '#9333ea' : '#0284c7'} />

              {/* Visor Screen */}
              <rect x="18" y="24" width="28" height="16" rx="8" fill={isSchemaMode ? '#1e0a38' : '#051329'} />

              {/* Glowing Eyes */}
              <circle cx="26" cy="32" r="3.5" fill={isSchemaMode ? '#c084fc' : '#38bdf8'} filter="url(#glowFilter)" className="cb-bot-eye" />
              <circle cx="38" cy="32" r="3.5" fill={isSchemaMode ? '#c084fc' : '#38bdf8'} filter="url(#glowFilter)" className="cb-bot-eye" />

              {/* Friendly Smile Indicator */}
              <path
                d="M 27 41 Q 32 44 37 41"
                fill="none"
                stroke={isSchemaMode ? '#c084fc' : '#38bdf8'}
                strokeWidth="1.8"
                strokeLinecap="round"
                className="cb-bot-smile"
              />

              {/* Collar Accent */}
              <path d="M 23 48 L 41 48" stroke={isSchemaMode ? '#c084fc' : '#38bdf8'} strokeWidth="2" strokeLinecap="round" opacity="0.6" />
            </svg>
          </div>
          <div className="cb-welcome-online-badge">
            <span className="cb-online-pulse-dot" style={{ background: isSchemaMode ? '#a855f7' : '#10b981' }} />
            <span>{isSchemaMode ? 'Schema Layer' : 'AI Ready'}</span>
          </div>
        </div>

        {/* Text Greeting */}
        <div className="cb-welcome-text-wrap">
          <div className="cb-welcome-pill-tag">
            {isTransportMode ? (
              <>
                <Car size={14} className="cb-welcome-sparkle-icon" color="#fb923c" />
                <span>Transport (VAHAN & APSRTC) Schema Layer</span>
              </>
            ) : isCivilSuppliesMode ? (
              <>
                <ShoppingBag size={14} className="cb-welcome-sparkle-icon" color="#60a5fa" />
                <span>Civil Supplies & PDS Schema Layer</span>
              </>
            ) : isGswsMode ? (
              <>
                <Landmark size={14} className="cb-welcome-sparkle-icon" color="#818cf8" />
                <span>GSWS Sachivalayam Schema Layer</span>
              </>
            ) : isStudentDropoutMode ? (
              <>
                <GraduationCap size={14} className="cb-welcome-sparkle-icon" color="#34d399" />
                <span>Student Dropout Usecase Schema Layer</span>
              </>
            ) : isMultiSchemaMode ? (
              <>
                <Database size={14} className="cb-welcome-sparkle-icon" color="#c084fc" />
                <span>Multi-Department Schema Layer</span>
              </>
            ) : isPensionMode ? (
              <>
                <Database size={14} className="cb-welcome-sparkle-icon" color="#38bdf8" />
                <span>NTR Pension Schema Layer</span>
              </>
            ) : isSchemaMode ? (
              <>
                <Database size={14} className="cb-welcome-sparkle-icon" color="#c084fc" />
                <span>Schema Chat Layer (Beta)</span>
              </>
            ) : (
              <>
                <Sparkles size={14} className="cb-welcome-sparkle-icon" />
                <span>AP Citizen 360 AI Assistant</span>
              </>
            )}
          </div>
          <h2 className="cb-welcome-title">
            {isTransportMode
              ? 'Query Transport (VAHAN & APSRTC) MDF Data'
              : isCivilSuppliesMode
                ? 'Query Civil Supplies & PDS MDF Data'
                : isGswsMode
                  ? 'Query GSWS Sachivalayam MDF Data'
                  : isStudentDropoutMode
                    ? 'Query Student Dropout Usecase MDF Data'
                    : isMultiSchemaMode
                      ? 'Query Selected MDF Schema Datasets'
                      : isPensionMode
                        ? 'Query NTR Pension Data & Beneficiaries'
                    : isSchemaMode
                      ? 'Explore Database Schemas & Relations'
                      : (userDisplayName && userDisplayName !== 'User'
                        ? `Hello ${userDisplayName}, how can I assist you today?`
                        : 'How can I assist you today?')}
          </h2>
          <p className="cb-welcome-desc">
            {isTransportMode
              ? 'Ask natural-language questions across vahan_all_details_tab, apsrtc_geography_organization_details, apsrtc_service_networking_tab, and service_operations_tracking.'
              : isCivilSuppliesMode
                ? 'Ask natural-language questions across ration_card_master, fps, commodity allocations, and PDS distributions.'
                : isGswsMode
                  ? 'Ask natural-language questions across village and ward secretariats, staff, volunteer mapping, and citizen service delivery.'
                  : isStudentDropoutMode
                    ? 'Ask natural-language questions across the Student Dropout Usecase MDF tables once their YAML schemas are added.'
                    : isMultiSchemaMode
                      ? `Strictly isolated to your selected schema datasets (${activeDepartment}). Only selected departments are queried.`
                      : isPensionMode
                        ? 'Ask natural-language questions across MONTHLY_ADDITIONS, UNPAID_PENSIONERS_DETAILS, deletions, and realtime SSP transactions.'
                    : isSchemaMode
                      ? 'Query database entities, table definitions, foreign keys, and underlying schema models in natural language.'
                      : 'Ask queries regarding citizen demographics, welfare scheme disbursements, and policy intelligence in Andhra Pradesh.'}
          </p>
        </div>

        {/* Capabilities Chips */}
        <div className="cb-welcome-features">
          {isSchemaMode ? (
            <>
              <div className="cb-welcome-feature-item">
                <TableProperties size={13} className="cb-feature-icon" />
                <span>Canonical Catalog</span>
              </div>
              <div className="cb-welcome-feature-item">
                <Network size={13} className="cb-feature-icon" />
                <span>Relational Joins</span>
              </div>
              <div className="cb-welcome-feature-item">
                <Binary size={13} className="cb-feature-icon" />
                <span>Column Data Types</span>
              </div>
            </>
          ) : (
            <>
              <div className="cb-welcome-feature-item">
                <Database size={13} className="cb-feature-icon" />
                <span>Real-time Data Lake</span>
              </div>
              <div className="cb-welcome-feature-item">
                <Compass size={13} className="cb-feature-icon" />
                <span>Natural Language to SQL</span>
              </div>
              <div className="cb-welcome-feature-item">
                <ShieldCheck size={13} className="cb-feature-icon" />
                <span>Policy Guardrails</span>
              </div>
            </>
          )}
        </div>

        {/* Frequently Asked Queries Carousel */}
        <div className="cb-welcome-faq-section">
          <div className="cb-welcome-faq-header">
            <span className="cb-welcome-faq-indicator">
              {isSchemaMode ? 'SUGGESTED SCHEMA QUERIES' : 'FREQUENTLY ASKED QUERIES'}
            </span>
            <span className="cb-welcome-faq-hint">Click any query to ask directly</span>
          </div>

          <div className="cb-welcome-marquee-wrapper">
            <div className="cb-welcome-marquee-track scroll-left">
              {marqueeItems.map((question, index) => (
                <button
                  key={`q1-${index}`}
                  type="button"
                  className="cb-welcome-faq-chip"
                  onClick={() => handleQueryClick(question)}
                  title={`Ask: "${question}"`}
                >
                  <span className="cb-welcome-chip-bullet">{isSchemaMode ? '🔍' : '💬'}</span>
                  <span className="cb-welcome-chip-text">{question}</span>
                  <ArrowUpRight size={14} className="cb-welcome-chip-arrow" />
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
export default WelcomeScreen;
