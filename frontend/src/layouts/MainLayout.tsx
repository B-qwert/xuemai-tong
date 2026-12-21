/** 主工作台布局：左侧导航 + 顶栏 + 中央业务区 + 常驻隐私页脚。 */

import { Button, Layout, Menu, Tooltip } from 'antd';
import type { MenuProps } from 'antd';
import {
  ChevronRight,
  LayoutDashboard,
  LibraryBig,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Waypoints,
} from 'lucide-react';
import { Link, Outlet, useLocation } from 'react-router-dom';

import { getApiMode } from '@/api/client';
import { ModeBadge } from '@/components/common/ModeBadge';
import { ModeBanner } from '@/components/common/ModeBanner';
import { Brand } from '@/components/layout/Brand';
import { PrivacyFooter } from '@/components/layout/PrivacyFooter';
import { useAppStore } from '@/stores/appStore';

import styles from './MainLayout.module.css';

const { Sider, Header, Content, Footer } = Layout;

function titleForPath(pathname: string): string {
  if (pathname.startsWith('/library/documents/')) return '资料详情';
  if (pathname.startsWith('/library')) return '资料管理';
  if (pathname.startsWith('/graph')) return '知识脉络';
  if (pathname.startsWith('/chat')) return '智能问答';
  if (pathname.startsWith('/dashboard')) return '概览';
  return '页面未找到';
}

function navKey(pathname: string): string {
  if (pathname.startsWith('/library')) return '/library';
  if (pathname.startsWith('/graph')) return '/graph';
  if (pathname.startsWith('/chat')) return '/chat';
  if (pathname.startsWith('/dashboard')) return '/dashboard';
  return '';
}

export function MainLayout(): React.ReactElement {
  const location = useLocation();
  const collapsed = useAppStore((state) => state.sidebarCollapsed);
  const setCollapsed = useAppStore((state) => state.setSidebarCollapsed);
  const mode = getApiMode();
  const menuItems: MenuProps['items'] = [
    {
      key: '/dashboard',
      icon: <LayoutDashboard size={18} aria-hidden="true" />,
      label: <Link to="/dashboard">概览</Link>,
    },
    {
      key: '/library',
      icon: <LibraryBig size={18} aria-hidden="true" />,
      label: <Link to="/library">资料管理</Link>,
    },
    {
      key: '/chat',
      icon: <MessageSquareText size={18} aria-hidden="true" />,
      label: <Link to="/chat">智能问答</Link>,
    },
    {
      key: '/graph',
      icon: <Waypoints size={18} aria-hidden="true" />,
      label: <Link to="/graph">知识脉络</Link>,
    },
  ];

  return (
    <Layout className={styles.shell}>
      <Sider
        className={styles.sider}
        width={208}
        collapsedWidth={72}
        collapsible
        collapsed={collapsed}
        trigger={null}
        breakpoint="lg"
        onBreakpoint={(broken) => {
          if (broken) setCollapsed(true);
        }}
        onCollapse={(value) => setCollapsed(value)}
        theme="light"
      >
        <div className={styles.siderInner}>
          <div className={styles.brandRow}>
            <Brand collapsed={collapsed} />
          </div>
          <div className={styles.navCaption}>{collapsed ? '导航' : '学习工作台'}</div>
          <nav aria-label="主导航">
            <Menu
              mode="inline"
              selectedKeys={[navKey(location.pathname)]}
              items={menuItems}
              inlineCollapsed={collapsed}
              className={styles.menu}
            />
          </nav>
          <div className={styles.siderSpacer} />
          <div className={styles.siderFoot}>
            {!collapsed && (
              <div className={styles.sideMode}>
                <ModeBadge mode={mode} compact />
              </div>
            )}
            <Tooltip title={collapsed ? '展开导航' : '收起导航'} placement="right">
              <Button
                type="text"
                className={styles.collapseButton}
                icon={
                  collapsed ? (
                    <PanelLeftOpen size={17} aria-hidden="true" />
                  ) : (
                    <PanelLeftClose size={17} aria-hidden="true" />
                  )
                }
                aria-label={collapsed ? '展开导航' : '收起导航'}
                onClick={() => setCollapsed(!collapsed)}
              >
                {!collapsed && '收起导航'}
              </Button>
            </Tooltip>
          </div>
        </div>
      </Sider>

      <Layout className={styles.main}>
        <Header className={styles.header}>
          <div className={styles.crumb} aria-label="当前位置">
            <span>学习工作台</span>
            <ChevronRight size={14} aria-hidden="true" />
            <strong>{titleForPath(location.pathname)}</strong>
          </div>
          <div className={styles.headerRight}>
            <ModeBadge mode={mode} compact />
          </div>
        </Header>
        <Content className={styles.content}>
          <div className={styles.contentInner}>
            <ModeBanner mode={mode} />
            <Outlet />
          </div>
        </Content>
        <Footer className={styles.footer}>
          <PrivacyFooter />
        </Footer>
      </Layout>
    </Layout>
  );
}
