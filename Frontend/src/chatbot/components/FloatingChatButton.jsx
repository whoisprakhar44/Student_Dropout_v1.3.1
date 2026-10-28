import React from 'react';
import { MessageSquare, X, Lock } from 'lucide-react';
import { useChatbot } from '../hooks/useChatbot';
import { VIEW_MODES } from '../constants/chatbotConstants';

export const FloatingChatButton = () => {
  const {
    viewMode,
    isChatOpen,
    openChat,
    closeChat,
    unreadCount,
    canAccessChatbot,
    isChatDisabledBySecurity,
    isDevToolsProtected,
    showSecurityToast
  } = useChatbot();

  // Privilege enforcement: If user has no privilege, do not even show the chatbot toggle icon
  if (canAccessChatbot === false) {
    return null;
  }

  // Only lock if DevTools inspection is restricted for this user AND security violation is active
  const isLocked = Boolean(isDevToolsProtected && isChatDisabledBySecurity);

  const handleClick = () => {
    // If DevTools protection warning triggered, disable chat option from UI
    if (isLocked) {
      showSecurityToast('🔒 Chat option is disabled due to active DevTools inspection.');
      return;
    }

    if (isChatOpen) {
      closeChat();
    } else {
      openChat(VIEW_MODES.MINI);
    }
  };

  return (
    <button
      className={`cb-floating-btn ${isLocked ? 'cb-btn-disabled' : ''}`}
      onClick={handleClick}
      aria-label={isLocked ? 'Chat disabled due to security policy' : (isChatOpen ? 'Close chat window' : 'Open chatbot assistant')}
      title={isLocked ? 'Chat disabled: DevTools inspection active' : (isChatOpen ? 'Close Chat' : 'Need help? Chat with AI')}
      style={isLocked ? {
        opacity: 0.55,
        cursor: 'not-allowed',
        background: 'linear-gradient(135deg, #475569, #334155)',
        boxShadow: '0 4px 12px rgba(0, 0, 0, 0.4)'
      } : {}}
    >
      {isLocked ? (
        <Lock size={22} color="#fca5a5" />
      ) : isChatOpen ? (
        <X size={26} />
      ) : (
        <>
          <svg xmlns="http://www.w3.org/2000/svg" width="25.204" height="24.475" viewBox="0 0 25.204 24.475">
            <path id="chatbot-icon_1_" data-name="chatbot-icon (1)" d="M11.79,5.988V4.825a2.955,2.955,0,0,1-.41-.191,2.5,2.5,0,0,1-1.036-3.1,2.541,2.541,0,0,1,.541-.81,2.5,2.5,0,0,1,.8-.539A2.461,2.461,0,0,1,12.645,0,2.486,2.486,0,0,1,14.4,4.247l-.012.012a2.613,2.613,0,0,1-.484.375,2.309,2.309,0,0,1-.41.191V5.988h5.841A3.173,3.173,0,0,1,22.5,9.153v.47h1.083a1.626,1.626,0,0,1,1.62,1.622v3.767a1.626,1.626,0,0,1-1.62,1.622H22.508v.425a3.175,3.175,0,0,1-3.168,3.164H11.327l-4.8,4.124a.529.529,0,0,1-.749-.059.539.539,0,0,1-.129-.379L5.9,20.217H5.859A3.168,3.168,0,0,1,2.7,17.058v-.425H1.622A1.626,1.626,0,0,1,0,15.012V11.244A1.626,1.626,0,0,1,1.62,9.622H2.7V9.151a3.168,3.168,0,0,1,3.16-3.162ZM16.968,9.7a1.92,1.92,0,1,1-1.92,1.92,1.92,1.92,0,0,1,1.92-1.92Zm-8.732,0a1.92,1.92,0,1,1-1.92,1.92A1.92,1.92,0,0,1,8.236,9.7Zm1.308,6.431a.467.467,0,0,1-.078-.078.447.447,0,0,1-.107-.279.453.453,0,0,1,.094-.285.492.492,0,0,1,.08-.08.66.66,0,0,1,.8-.016,4.586,4.586,0,0,0,1.155.664,3.048,3.048,0,0,0,1.122.205,3.318,3.318,0,0,0,1.134-.226,5.207,5.207,0,0,0,1.179-.66.664.664,0,0,1,.8.037.615.615,0,0,1,.076.084.455.455,0,0,1,.086.287.478.478,0,0,1-.119.277.47.47,0,0,1-.088.078,6.273,6.273,0,0,1-1.5.82,4.569,4.569,0,0,1-1.544.293,4.352,4.352,0,0,1-1.55-.263,5.7,5.7,0,0,1-1.52-.853h0Zm9.793-9.081H5.859a2.1,2.1,0,0,0-2.1,2.1v7.906a2.1,2.1,0,0,0,2.1,2.1h.65A.535.535,0,0,1,7,19.725L6.8,22.715l3.958-3.406a.525.525,0,0,1,.375-.154h8.2a2.1,2.1,0,0,0,2.1-2.1V9.151a2.1,2.1,0,0,0-2.094-2.1Z" transform="translate(0 0)" fill="#fff"/>
          </svg>
          {unreadCount > 0 && (
            <span className="cb-unread-badge" aria-label={`${unreadCount} unread messages`}>
              {unreadCount > 9 ? '9+' : unreadCount}
            </span>
          )}
        </>
      )}
    </button>
  );
};

export default FloatingChatButton;
