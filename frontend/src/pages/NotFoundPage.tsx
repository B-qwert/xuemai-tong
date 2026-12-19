/**
 * 404 页。
 */

import { Button, Result } from 'antd';
import { useNavigate } from 'react-router-dom';

export function NotFoundPage(): React.ReactElement {
  const navigate = useNavigate();
  return (
    <Result
      status="404"
      title="404"
      subTitle="页面不存在"
      extra={
        <Button type="primary" onClick={() => navigate('/dashboard')}>
          返回概览
        </Button>
      }
    />
  );
}
