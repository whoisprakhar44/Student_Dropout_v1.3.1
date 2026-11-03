/**
 * Suggestions Service Layer
 *
 * Implements client-side caching & API communication for question suggestions & embeddings.
 */

import { STORAGE_KEYS } from '../constants/chatbotConstants';
import { indexedDbService } from './indexedDbService';
import { apiFetch, getUserName, getCmfsId } from './apiClient';
import { chatStorage } from './chatStorage';
import { chatWebSocketService } from './chatWebSocketService';

/**
 * Fallback Suggestions
 */
const FALLBACK_SUGGESTIONS = [
  {
    id: '001',
    question: 'How many male and female citizens are in the BC social category?',
    intent: 'equity_risk_slice',
    topic: 'social_category',
    degree: '1',
    tables: 'ap_citizen360.dim_person',
    embedding: new Array(768).fill(0).map((_, i) => Math.sin(i * 0.1))
  },
  {
    id: '002',
    question: 'What are the top 5 event types recorded in the event details table?',
    intent: 'event_summary',
    topic: 'event_analytics',
    degree: '1',
    tables: 'ap_citizen360.fact_event_details',
    embedding: new Array(768).fill(0).map((_, i) => Math.cos(i * 0.1))
  },
  {
    id: '003',
    question: 'Calculate the total disbursed amount to the SC category across all schemes.',
    intent: 'scheme_disbursement',
    topic: 'welfare_finance',
    degree: '1',
    tables: 'ap_citizen360.fact_scheme_disbursement',
    embedding: new Array(768).fill(0).map((_, i) => Math.sin(i * 0.2))
  },
  {
    id: '004',
    question: 'Find the number of citizens residing in each district.',
    intent: 'demographic_distribution',
    topic: 'district_demographics',
    degree: '2',
    tables: 'ap_citizen360.dim_person, ap_citizen360.dim_district',
    embedding: new Array(768).fill(0).map((_, i) => Math.cos(i * 0.2))
  },
  {
    id: '005',
    question: 'What is the total annual benefit for active enrollments grouped by scheme name?',
    intent: 'scheme_benefit_analysis',
    topic: 'entitlements',
    degree: '2',
    tables: 'ap_citizen360.fact_entitlement, ap_citizen360.dim_scheme',
    embedding: new Array(768).fill(0).map((_, i) => Math.sin(i * 0.3))
  }
];

/**
 * API URL
 */
const getApiBaseUrl = () => {
  let url = (import.meta.env.VITE_SUGGESTIONS_API_BASE_URL || import.meta.env.VITE_CHATBOT_API_URL || 'http://localhost:8000').trim();
  url = url.replace(/\/+$/, '');
  if (url.endsWith('/ask')) {
    return url;
  }
  return `${url}/ask`;
};

/**
 * Memory Cache
 */
let inMemorySuggestionsCache = [];

export const suggestionsService = {
  getCachedSuggestions: async () => {
    if (inMemorySuggestionsCache.length > 0) {
      return inMemorySuggestionsCache;
    }

    try {
      const suggestions = await indexedDbService.getAllSuggestions();

      if (suggestions?.length) {
        inMemorySuggestionsCache = suggestions;
        return suggestions;
      }
    } catch (err) {
      console.warn('IndexedDB read failed:', err);
    }

    try {
      const raw = localStorage.getItem(
        STORAGE_KEYS.SUGGESTIONS_CACHE
      );

      if (raw) {
        const parsed = JSON.parse(raw);
        inMemorySuggestionsCache = parsed;
        return parsed;
      }
    } catch (err) {
      console.warn('localStorage read failed:', err);
    }

    return [];
  },

  getCachedUpdatedAt: async () => {
    try {
      const timestamp = await indexedDbService.getUpdatedAt();

      if (timestamp) {
        return timestamp;
      }
    } catch (err) {
      console.warn(err);
    }

    return (
      localStorage.getItem(
        STORAGE_KEYS.SUGGESTIONS_UPDATED_AT
      ) || null
    );
  },

  saveSuggestionsCache: async (
    suggestions,
    updatedAt
  ) => {
    try {
      const cleaned = suggestions
        .map((item, index) => ({
          id: item.id || `sug_${index}`,
          question:
            item.question ||
            item.text ||
            item.title ||
            '',
          intent: item.intent || '',
          topic: item.topic || '',
          use_case: item.use_case || '',
          difficulty: item.difficulty || '',
          embedding: Array.isArray(item.embedding)
            ? item.embedding
            : []
        }))
        .filter(
          item =>
            item.question &&
            item.question.trim().length > 0
        );

      inMemorySuggestionsCache = cleaned;

      await indexedDbService.saveSuggestions(
        cleaned,
        updatedAt
      );

      const textOnly = cleaned.map(
        ({ embedding, ...rest }) => rest
      );

      localStorage.setItem(
        STORAGE_KEYS.SUGGESTIONS_CACHE,
        JSON.stringify(textOnly)
      );

      if (updatedAt) {
        localStorage.setItem(
          STORAGE_KEYS.SUGGESTIONS_UPDATED_AT,
          updatedAt
        );
      }
    } catch (err) {
      console.warn(
        'Failed saving suggestions cache:',
        err
      );
    }
  },

  isSuggestionsDisabled: () => {
    return (
      localStorage.getItem(
        STORAGE_KEYS.SUGGESTIONS_DISABLED
      ) === 'true'
    );
  },

  setSuggestionsDisabled: disabled => {
    localStorage.setItem(
      STORAGE_KEYS.SUGGESTIONS_DISABLED,
      disabled ? 'true' : 'false'
    );
  },

  loadSuggestions: async () => {
    const baseUrl = getApiBaseUrl();

    const cachedItems =
      await suggestionsService.getCachedSuggestions();

    const cachedUpdatedAt =
      await suggestionsService.getCachedUpdatedAt();

    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const username = (name || cfmsId || chatStorage.getStoredUsername() || 'user').trim();

    // 1. Try WebSocket first if connected
    try {
      const wsConnected = await chatWebSocketService.ensureConnected(1500);
      if (wsConnected) {
        const metaRes = await chatWebSocketService.getSuggestionsMeta();
        const serverUpdatedAt = metaRes?.data?.updated_at || metaRes?.updated_at;

        if (cachedItems.length > 0 && cachedUpdatedAt && cachedUpdatedAt === serverUpdatedAt) {
          return cachedItems;
        }

        const fullRes = await chatWebSocketService.getSuggestions(-1);
        const items = fullRes?.data?.suggestions || fullRes?.suggestions || fullRes?.data || [];
        if (Array.isArray(items) && items.length > 0) {
          await suggestionsService.saveSuggestionsCache(
            items,
            serverUpdatedAt || fullRes?.data?.updated_at || new Date().toISOString()
          );
          return await suggestionsService.getCachedSuggestions();
        }
      }
    } catch (wsErr) {
      console.warn('[Suggestions] WS suggestions load failed, falling back to HTTP:', wsErr.message);
    }

    try {
      /**
       * STEP 1
       * CHECK UPDATED_AT (HTTP fallback)
       */
      const metaRes = await apiFetch(baseUrl, {
        method: 'POST',
        body: JSON.stringify({
          action: 'suggestions_meta',
          username,
          name: name || undefined,
          userId: cfmsId || username,
          user_id: cfmsId || username,
          cfmsId: cfmsId || undefined,
          cfms_id: cfmsId || undefined,
        })
      });

      if (!metaRes.ok) {
        throw new Error(
          `Meta API failed: ${metaRes.status}`
        );
      }

      const metaData = await metaRes.json();

      const serverUpdatedAt =
        metaData?.updated_at;

      /**
       * STEP 2
       * CACHE HIT
       */
      if (
        cachedItems.length > 0 &&
        cachedUpdatedAt &&
        cachedUpdatedAt === serverUpdatedAt
      ) {
        return cachedItems;
      }

      /**
       * STEP 3
       * FETCH FULL SUGGESTIONS
       */
      const fullRes = await apiFetch(baseUrl, {
        method: 'POST',
        body: JSON.stringify({
          action: 'suggestions',
          limit: -1,
          username,
          name: name || undefined,
          userId: cfmsId || username,
          user_id: cfmsId || username,
          cfmsId: cfmsId || undefined,
          cfms_id: cfmsId || undefined,
        })
      });

      if (!fullRes.ok) {
        throw new Error(
          `Suggestions API failed: ${fullRes.status}`
        );
      }

      const fullData =
        await fullRes.json();

      const items =
        fullData?.suggestions ||
        fullData?.fewshots ||
        fullData?.data ||
        fullData?.result ||
        [];

      if (
        Array.isArray(items) &&
        items.length > 0
      ) {
        await suggestionsService.saveSuggestionsCache(
          items,
          serverUpdatedAt ||
          fullData?.updated_at ||
          new Date().toISOString()
        );

        return await suggestionsService.getCachedSuggestions();
      }
    } catch (error) {
      console.error(
        'Suggestions API Error:',
        error
      );
    }

    /**
     * STEP 4
     * FALLBACK TO CACHE
     */
    if (cachedItems.length > 0) {
      return cachedItems;
    }

    /**
     * STEP 5
     * FALLBACK MOCK DATA
     */
    await suggestionsService.saveSuggestionsCache(
      FALLBACK_SUGGESTIONS,
      new Date().toISOString()
    );

    return FALLBACK_SUGGESTIONS;
  }
};

export default suggestionsService;
