# Release Notes — Frontend: Chat Query Engine (CQE) v1.5.6

**Platform:** AP Citizen 360 Enterprise NL2SQL Data Platform  
**Subsystem:** Embeddable Production Chatbot Component & Provider (`<ChatbotProvider>`)  
**Target Applications:** State Government Portals & Departmental Dashboards  
**Version:** CQE 1.5.6  
**Build Tooling:** Vite 5.4 · React 18 · Tailwind CSS · Lucide Icons  
**Release Classification:** Production Component Release  

---

## 1. Executive Summary

Frontend Chat Query Engine (CQE) v1.5.6 delivers the production-ready, embeddable conversational query component designed for direct integration across various Andhra Pradesh state government web portals and departmental dashboards. 

Encapsulated entirely within `<ChatbotProvider>`, this component gives authorized users immediate, natural-language conversational access to state data without navigating complex query interfaces. CQE v1.5.6 features seamless dual-layer conversation modes, a multi-department schema dataset selector spanning 9 state departments, real-time planner execution tracking, dynamic Server-Driven UI (SDUI) security controls, in-thread interactive charting, voice dictation, and read-aloud audio playback.

---

## 2. Embeddable Chatbot Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    <ChatbotProvider> Context & State Engine                 │
│         SSO / JWT Auth · SDUI Governance · Hybrid WebSocket / HTTP          │
├──────────────────────────────────────┬──────────────────────────────────────┤
│       Floating Mini Chat Widget      │      Fullscreen Chat Workspace       │
│      Compact Quick-Query Drawer      │    Session Sidebar · About Schema    │
├──────────────────────────────────────┴──────────────────────────────────────┤
│                           Dual Conversation Modes                           │
│      [Curated Mode] Consolidated Data  |  [Schema Mode] Multi-Department    │
├─────────────────────────────────────────────────────────────────────────────┤
│                          In-Thread Response Surface                         │
│   Formatted Markdown · Dynamic SQL Viewer · Interactive Data Table Grid     │
│   One-Click SVG Charts (Bar / Line / Pie) · Voice Dictation & Read-Aloud   │
├─────────────────────────────────────────────────────────────────────────────┤
│                     Client-Enforced SDUI Governance                         │
│  CSV/Excel Export Gates · Content Copy Lock · Browser DevTools Protection   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Production Component Features

### 3.1 Seamless Host Portal Integration (`<ChatbotProvider>`)
* **Zero-Collision Context**: The entire chatbot experience runs inside `<ChatbotProvider>`, isolating all styling, state, and event listeners from the parent government host application.
* **Automatic Session Resumption**: Preserves ongoing conversation threads across tab reloads using defensive local storage synchronization.
* **Dual View Interfaces**:
  * **Floating Mini Widget (`MiniChatWindow`)**: Unobtrusive floating launcher and drawer for fast queries while browsing the host portal.
  * **Fullscreen Workspace (`FullScreenChat`)**: Expanded view with thread history sidebar, search, and detailed schema documentation viewer.

### 3.2 Dual Conversation Layers: Curated vs. Schema Modes
* **Curated Layer**: Designed for top-level analytical inquiries against consolidated Citizen 360 and Community 360 data models. Accessible via the mode switcher slider or "Open Curated Chat".
* **Schema Layer**: Dedicated environment for querying raw relational multi-department operational databases.
* **Clean Boundary Enforcement**: Removed legacy `ap_citizen360` from the Schema dataset picker, establishing clear operational distinction between consolidated analytical models and relational schemas.

### 3.3 Multi-Department Schema Dataset Selector
* **9 State Government Domains Supported**:
  * **School Education**: Student enrollments, dropout analytics, district infrastructure, teacher deployment.
  * **Transport**: Vehicle registrations, driving license lifecycle, RTA permits, quarterly tax collection.
  * **Energy**: DISCOM-wise operations (APCPDCL, APEPDCL, APSPDCL, APTRANSCO, APGENCO), substation loads, billing determinants.
  * **Pension**: YSR Pension Kanuka disbursements, beneficiary demographics, active payment validation.
  * **Higher Education**: State universities, degree colleges, faculty strengths, specialized course enrollments.
  * **Civil Supplies**: PDS commodity distribution, ration card counts, fair price shop networks.
  * **GSWS**: Grama & Ward Sachivalayam citizen service requests, SLA tracking, grievance resolutions.
  * **Public Health**: State hospital infrastructure, bed availability, clinical welfare metrics.
  * **WDCW**: Women Development & Child Welfare, Anganwadi networks, nutrition tracking.
* **Selector Controls**:
  * Interactive popover with multi-select checkboxes and department category badges.
  * Fast-action triggers: **"All"** (select all available datasets) and **"Reset"** (revert to School Education default).
  * Strict department isolation passed directly in query payloads to guarantee scoped RAG retrieval.

### 3.4 Context-Aware Welcome Screens & Suggestions Engine
* **Dynamic Department Greetings**: Switching active departments updates the welcome hero screen with tailored branding, icons, and contextual prompt starters.
* **Intelligent Suggestions Engine**: Keystroke-debounced suggestion chips scored against user input, allowing one-click query submission or quick insertion.

### 3.5 In-Thread Interactive Data Tables & SVG Visualizations
* **Interactive Data Grid (`ChatTable`)**:
  * Sortable, high-performance table view capable of rendering complete result sets.
  * Granular CSV and Excel export triggers governed dynamically by user role permissions.
* **Dynamic Chart Generation (`ChatCharts`)**:
  * Automatically detects numeric metrics and categorical dimensions in query results.
  * Generates clean, responsive SVG charts directly inside the conversation thread:
    * **Bar Charts**: Categorical comparisons across districts, mandals, or departments.
    * **Line Charts**: Temporal trends and time-series distributions.
    * **Pie Charts**: Proportional composition and percentage breakdowns.

### 3.6 Speech-to-Text & Text-to-Speech Voice Capabilities
* **Voice Dictation**: Web Speech API speech-to-text integration enabling users to speak questions via the microphone icon with live feedback.
* **Read-Aloud Response Playback**: Built-in audio synthesis engine allowing users to listen to summaries and natural-language answers with listen/stop controls.

### 3.7 Server-Driven UI (SDUI) Security Governance
* **Client Privilege Enforcement**: Ingests permissions dynamically via `/api/sdui/privileges` or WebSocket handshake without requiring code rebuilds:
  * `allowChatbotAccess`: Master gate controlling component availability.
  * `schema_layer`: Toggles visibility and access to relational schema datasets.
  * `allowTableExport`: Governs display of CSV and Excel export buttons on data tables.
  * `content_copy_protection`: Enforces CSS and event barriers to block text selection and right-click copying.
  * `devtools_protection`: Automated monitoring detects browser developer inspection and displays an active security lockout until closed.

### 3.8 Real-Time Planner Progress Streaming
* **Multi-Node Progress Display (`LoadingAnimation`)**: Visually indicates backend execution stages (`Queued`, `Worker Assigned`, `Safety Check`, `Synthesizing SQL`, `Executing Query`, `Formatting`) with live animated badges.
* **Cancellation Support**: Allows users to immediately cancel in-flight queries via a dedicated stop button, reclaiming queue resources.

### 3.9 Resilient Hybrid Transport
* **WebSocket-First**: Multiplexes queries, progress updates, cancellation signals, and session synchronization over a single persistent socket.
* **Automatic HTTP Fallback**: Transparently switches to RESTful HTTP endpoints (`POST /ask`) with Server-Sent Events (SSE) if network firewalls restrict WebSockets.

---

## 4. Production Component File Structure

```
Frontend/src/chatbot/
├── ChatbotProvider.jsx        # Context state, session lifecycle, SDUI privileges
├── components/
│   ├── ChatHeader.jsx         # Widget title, layer status, minimize/expand controls
│   ├── ChatInput.jsx          # Voice mic, dataset picker popover, suggestions
│   ├── ChatMessage.jsx        # Markdown renderer, SQL toggle, data table & chart triggers
│   ├── ChatTable.jsx          # Sortable grid with governed CSV/Excel export
│   ├── ChatCharts.jsx         # Dynamic SVG Bar, Line, and Pie visualizations
│   ├── MiniChatWindow.jsx     # Floating responsive widget for host portals
│   ├── FullScreenChat.jsx     # Expanded workspace with history navigation
│   ├── WelcomeScreen.jsx      # Department-branded starters and prompt templates
│   ├── LoadingAnimation.jsx   # Multi-node planner progress indicator
│   └── AboutSchemaView.jsx    # Canonical schema and column definitions viewer
├── services/
│   ├── chatbotApi.js          # HTTP API client, payload sanitization, fallback
│   ├── chatWebSocketService.js# WebSocket transport, reconnect, event pub/sub
│   └── speechService.js       # Voice synthesis & dictation handlers
└── styles/
    └── chatbot.css            # Complete design tokens, responsive styles, dark mode
```

---

## 5. Verification & Build Confirmation

* **Production Compilation**: Tested and verified with Vite 5.4:
  ```bash
  cd Frontend
  npm run build
  # Production build output: dist/assets/index.js (983 kB minified, 273 kB gzipped)
  # Completed in ~9.8s with 0 errors
  ```
* **Host Application Compatibility**: Fully verified for injection into state government portals across modern desktop and mobile browsers.

---

*CQE v1.5.6 Frontend Component Release — Enterprise natural language data discovery for state portals.*
