/** 三栏问答布局：会话侧栏 + 中央问答区 + 右侧引用/知识脉络面板。 */

import { useState, type ReactNode } from 'react';
import { Button, Drawer } from 'antd';
import { PanelRightOpen, Sparkles } from 'lucide-react';

import { getApiMode } from '@/api/client';
import { ChatSidebar } from '@/components/chat/ChatSidebar';
import { KnowledgePanel } from '@/components/chat/KnowledgePanel';
import { ModeBadge } from '@/components/common/ModeBadge';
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
  const mode = getApiMode();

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
            <span className={styles.subtitle}>以你的课程资料为依据，跨学期追溯知识</span>
          </div>
          <div className={styles.topActions}>
            <ModeBadge mode={mode} compact />
            <Button
              size="small"
              className={styles.panelToggle}
              icon={<PanelRightOpen size={15} aria-hidden="true" />}
              onClick={() => setPanelOpen(true)}
            >
              引用与脉络
            </Button>
          </div>
        </header>
        <div className={styles.bannerSlot}>
          <ModeBanner mode={mode} />
        </div>
        <div className={styles.columns}>
          <main className={styles.main}>{children}</main>
          <aside className={styles.side} aria-label="引用与知识脉络">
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
        title="引用与知识脉络"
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
