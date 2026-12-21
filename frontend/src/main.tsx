/**
 * 应用入口。
 */

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider, App as AntdApp } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { BrowserRouter } from 'react-router-dom';

import { AppRoutes } from '@/App';
import { AppErrorBoundary } from '@/components/common/AppErrorBoundary';
import '@/index.css';

const container = document.getElementById('root');
if (!container) {
  throw new Error('找不到 #root 容器');
}

createRoot(container).render(
  <StrictMode>
    <ConfigProvider
      locale={zhCN}
      button={{ autoInsertSpace: false }}
      theme={{
        token: {
          colorPrimary: '#1677ff',
          colorInfo: '#1677ff',
          colorSuccess: '#389e0d',
          colorWarning: '#d48806',
          colorError: '#cf1322',
          colorText: '#16263d',
          colorTextSecondary: '#5d6f84',
          colorBorder: '#dce5ef',
          colorBgLayout: '#f3f6fa',
          colorLink: '#0f4c9c',
          borderRadius: 8,
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", sans-serif',
        },
        components: {
          Button: { borderRadius: 6, controlHeight: 36 },
          Menu: { itemBorderRadius: 8, itemHeight: 42 },
          Layout: { headerBg: '#ffffff', bodyBg: '#f3f6fa' },
        },
      }}
    >
      <AntdApp>
        <AppErrorBoundary>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AppErrorBoundary>
      </AntdApp>
    </ConfigProvider>
  </StrictMode>,
);
