/** 轻量全局偏好：仅界面折叠状态和隐私提示确认，不保存对话或任何密钥。 */

import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

interface AppState {
  sidebarCollapsed: boolean;
  privacyAcknowledged: boolean;
  setSidebarCollapsed: (collapsed: boolean) => void;
  toggleSidebar: () => void;
  acknowledgePrivacy: () => void;
  resetPrivacyAck: () => void;
}

export const useAppStore = create<AppState>()(
  persist(
    (set) => ({
      sidebarCollapsed: false,
      privacyAcknowledged: false,
      setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),
      toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
      acknowledgePrivacy: () => set({ privacyAcknowledged: true }),
      resetPrivacyAck: () => set({ privacyAcknowledged: false }),
    }),
    {
      name: 'xuemai-app-prefs',
      version: 1,
      storage: createJSONStorage(() => localStorage),
      partialize: (state) => ({
        sidebarCollapsed: state.sidebarCollapsed,
        privacyAcknowledged: state.privacyAcknowledged,
      }),
    },
  ),
);
