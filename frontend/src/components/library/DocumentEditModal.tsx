import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select } from 'antd';

import { getApiMode, isApiError } from '@/api/client';
import type { DocType, DocumentListItem, DocumentUpdate } from '@/types/library';
import { DOC_TYPE_LABEL } from '@/utils/labels';

import classes from './FormModal.module.css';

interface DocumentEditValues {
  title: string;
  doc_type: DocType;
  description?: string;
}

interface DocumentEditModalProps {
  open: boolean;
  document: Pick<DocumentListItem, 'title' | 'doc_type' | 'description'>;
  onCancel: () => void;
  onSave: (payload: DocumentUpdate) => Promise<void>;
}

/** OpenAPI DocumentUpdate：只编辑 title/doc_type/description，不改课程、学期或版本。 */
export function DocumentEditModal({
  open,
  document,
  onCancel,
  onSave,
}: DocumentEditModalProps): React.ReactElement {
  const [form] = Form.useForm<DocumentEditValues>();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<{ code: string; message: string } | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!open) return;
    setSubmitError(null);
    form.setFieldsValue({
      title: document.title,
      doc_type: document.doc_type,
      description: document.description ?? '',
    });
  }, [open, document, form]);

  const handleFinish = async (values: DocumentEditValues): Promise<void> => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await onSave({
        title: values.title.trim(),
        doc_type: values.doc_type,
        // DocumentUpdate.description 是 string（maxLength 1000），空字符串用于清空说明。
        description: (values.description ?? '').trim(),
      });
      onCancel();
    } catch (error) {
      setSubmitError(
        isApiError(error)
          ? { code: error.code, message: error.message }
          : {
              code: 'UNKNOWN',
              message: error instanceof Error ? error.message : '保存失败，请重试。',
            },
      );
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      title="编辑资料信息"
      onCancel={() => {
        if (!submitting) onCancel();
      }}
      footer={null}
      width={580}
      maskClosable={!submitting}
      closable={!submitting}
      destroyOnHidden
    >
      <Form<DocumentEditValues>
        form={form}
        layout="vertical"
        requiredMark="optional"
        className={classes.form}
        onFinish={(values) => void handleFinish(values)}
        disabled={submitting}
      >
        <p className={classes.hint}>
          按 OpenAPI 的 DocumentUpdate
          契约，仅可修改资料标题、资料类型与说明；所属课程、学期及历史版本不在本表单中修改。
        </p>
        {getApiMode() === 'mock' && (
          <Alert
            type="info"
            showIcon
            message="Mock 模拟操作"
            description="保存只会更新浏览器内存中的样例资料，不会写入真实数据库。"
            style={{ marginBottom: 14 }}
          />
        )}
        <Form.Item
          label="资料标题"
          name="title"
          rules={[
            { required: true, whitespace: true, message: '请输入资料标题' },
            { max: 200, message: '资料标题不超过 200 个字符' },
          ]}
        >
          <Input maxLength={200} showCount autoFocus placeholder="例如：机器学习课件" />
        </Form.Item>
        <Form.Item
          label="资料类型"
          name="doc_type"
          rules={[{ required: true, message: '请选择资料类型' }]}
        >
          <Select<DocType>
            options={(Object.keys(DOC_TYPE_LABEL) as DocType[]).map((value) => ({
              value,
              label: DOC_TYPE_LABEL[value],
            }))}
          />
        </Form.Item>
        <Form.Item
          label="资料说明"
          name="description"
          rules={[{ max: 1000, message: '资料说明不超过 1000 个字符' }]}
        >
          <Input.TextArea
            rows={3}
            maxLength={1000}
            showCount
            placeholder="可选：记录章节、用途或版本说明"
          />
        </Form.Item>
        {submitError && (
          <Alert
            className={classes.error}
            type="error"
            showIcon
            message="保存失败"
            description={`${submitError.code} · ${submitError.message}`}
          />
        )}
        <div className={classes.actions}>
          <Button onClick={onCancel} disabled={submitting}>
            取消
          </Button>
          <Button type="primary" htmlType="submit" loading={submitting} disabled={submitting}>
            保存修改
          </Button>
        </div>
      </Form>
    </Modal>
  );
}
