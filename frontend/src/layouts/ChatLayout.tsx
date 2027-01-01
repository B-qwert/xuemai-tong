/** 三栏问答布局：会话侧栏 + 中央问答区 + 右侧引用/知识脉络面板。 */

import { useState, type ReactNode } from 'react';
import { Button, Drawer } from 'antd';
import { PanelRightOpen, Sparkles } from 'lucide-react';

import { ChatSidebar } from '@/components/chat/ChatSidebar';
import { KnowledgePanel } from '@/components/chat/KnowledgePanel';
import { ModeBanner } from '@/components/common/ModeBanner';
import { PrivacyFooter } from '@/components/layout/PrivacyFooter';
import type { CitationSummary } from '@/types/chat';

import styles from './ChatLayout.module.css';

interface ChatLayoutProps {
  children: ReactNode;
  onCitationClick: (citation: CitationSummary) => void;
}

export function ChatLayout({ children, onCitationClick }: ChatLayoutProps): React.ReactElement {
  const [panelOpen, setPanelOpen] = useState(false);
  return (
    <div className={styles.shell}>
      <ChatSidebar />
      <div className={styles.workspace}>
        <header className={styles.topbar}>
          <div className={styles.titleWrap}>
            <span className={styles.titleIcon} aria-hidden="true">
              <Sparkles size={17} />
            </span>
            <h1>智能问答</h1>
            <span className={styles.subtitle}>基于你的课程资料回答，并标出出处</span>
          </div>
          <div className={styles.topActions}>
            <Button
              size="small"
              className={styles.panelToggle}
              icon={<PanelRightOpen size={15} aria-hidden="true" />}
              onClick={() => setPanelOpen(true)}
            >
              引用与出处
            </Button>
          </div>
        </header>
        <div className={styles.bannerSlot}>
          <ModeBanner />
        </div>
        <div className={styles.columns}>
          <main className={styles.main}>{children}</main>
          <aside className={styles.side} aria-label="回答出处">
            <KnowledgePanel onCitationClick={onCitationClick} />
          </aside>
        </div>
        <footer className={styles.footer}>
          <PrivacyFooter />
        </footer>
      </div>

      <Drawer
        open={panelOpen}
        onClose={() => setPanelOpen(false)}
        title="引用与相关知识点"
        width={352}
        destroyOnHidden
      >
        <div className={styles.drawerBody}>
          <KnowledgePanel
            onCitationClick={(citation) => {
              setPanelOpen(false);
              onCitationClick(citation);
            }}
          />
        </div>
      </Drawer>
    </div>
  );
}
