/** Explicit human-confirmed prerequisite registration. Never auto-upgrades related_to. */

import { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Tag } from 'antd';

import { createPrerequisite, getConcept } from '@/api/graph';
import { isAbortedError, toApiError } from '@/api/client';
import type { Concept } from '@/types/graph';
import {
  commonEvidenceCandidates,
  type EvidenceCandidate,
} from '@/utils/prerequisiteEvidence';

import styles from './PrerequisiteForm.module.css';

function shortQuote(value: string): string {
  const clean = value.replace(/\s+/g, ' ').trim();
  return clean.length > 72 ? `${clean.slice(0, 72)}…` : clean;
}

interface PrerequisiteFormProps {
  concepts: Concept[];
  onChanged: () => void;
  /** Mock samples are read-only and must not pretend a relationship was written. */
  disabled?: boolean;
}

export function PrerequisiteForm({
  concepts,
  onChanged,
  disabled = false,
}: PrerequisiteFormProps): React.ReactElement {
  const [sourceId, setSourceId] = useState('');
  const [targetId, setTargetId] = useState('');
  const [evidence, setEvidence] = useState<EvidenceCandidate[]>([]);
  const [evidenceId, setEvidenceId] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitMessage, setSubmitMessage] = useState<string | null>(null);

  const source = useMemo(
    () => concepts.find((item) => item.id === sourceId),
    [concepts, sourceId],
  );
  const target = useMemo(
    () => concepts.find((item) => item.id === targetId),
    [concepts, targetId],
  );
  const selectedEvidence = evidence.find((item) => item.chunk_id === evidenceId);

  useEffect(() => {
    setEvidence([]);
    setEvidenceId('');
    setEvidenceError(null);
    setSubmitError(null);
    setSubmitMessage(null);
    setConfirmed(false);
    if (!sourceId || !targetId || sourceId === targetId || disabled) return;
    const controller = new AbortController();
    setEvidenceLoading(true);
    Promise.all([getConcept(sourceId, controller.signal), getConcept(targetId, controller.signal)])
      .then(([sourceDetail, targetDetail]) => {
        if (controller.signal.aborted) return;
        const candidates = commonEvidenceCandidates(
          sourceDetail.occurrences ?? [],
          targetDetail.occurrences ?? [],
        );
        setEvidence(candidates);
        setEvidenceId(candidates[0]?.chunk_id ?? '');
        if (candidates.length === 0) {
          setEvidenceError(
            '没有同时包含这两个概念的当前 READY 证据块；未建立先修关系。普通相关不会被自动升级。',
          );
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isAbortedError(error)) return;
        setEvidenceError(`证据候选加载失败：${toApiError(error).message}`);
      })
      .finally(() => {
        if (!controller.signal.aborted) setEvidenceLoading(false);
      });
    return () => controller.abort();
  }, [sourceId, targetId, disabled]);

  const handleSubmit = async (): Promise<void> => {
    setSubmitError(null);
    setSubmitMessage(null);
    if (!sourceId || !targetId) {
      setSubmitError('请选择先修概念与后继概念。');
      return;
    }
    if (sourceId === targetId) {
      setSubmitError('先修概念与后继概念不能相同，已拒绝自环。');
      return;
    }
    if (!evidenceId) {
      setSubmitError('缺少同时包含两个概念的真实证据块，未建立先修关系。');
      return;
    }
    if (!confirmed) {
      setSubmitError('请先核对并确认原文明确表达了先修依赖；仅共现不构成先修。');
      return;
    }
    setSubmitting(true);
    try {
      const result = await createPrerequisite({
        source_concept_id: sourceId,
        target_concept_id: targetId,
        evidence_chunk_id: evidenceId,
        human_confirmed: true,
      });
      const assessment = result.assessment;
      setSubmitMessage(
        assessment?.final_confidence != null
          ? `${result.message} 服务端置信度 ${assessment.final_confidence.toFixed(3)}；依据原句：${assessment.sentence ?? ''}`
          : result.message,
      );
      onChanged();
    } catch (error: unknown) {
      setSubmitError(toApiError(error).message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <details className={styles.form}>
      <summary>人工确认先修关系</summary>
      <p className={styles.note}>
        你在此确认的“先修 → 后继”方向必须由当前 READY 原句明确支持。提交后服务端会定位原句、执行依赖句式与方向门禁，并由语义判定器确认；无法确认时失败关闭，不写入先修关系。普通相关
        related_to 不会被自动推断或升级。
      </p>
      {disabled && (
        <Alert
          type="info"
          showIcon
          message="Mock 样例为只读展示，不写入先修关系。"
        />
      )}
      <div className={styles.field}>
        <label htmlFor="prerequisite-source">先修概念（A，边的起点）</label>
        <select
          id="prerequisite-source"
          aria-label="先修概念"
          value={sourceId}
          disabled={disabled}
          onChange={(event) => setSourceId(event.target.value)}
        >
          <option value="">请选择先修概念</option>
          {concepts.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </div>
      <div className={styles.direction} aria-hidden="true">
        <Tag color="orange">A 先修</Tag>
        <span>→</span>
        <Tag color="default">B 后继</Tag>
      </div>
      <div className={styles.field}>
        <label htmlFor="prerequisite-target">后继概念（B，边的终点）</label>
        <select
          id="prerequisite-target"
          aria-label="后继概念"
          value={targetId}
          disabled={disabled}
          onChange={(event) => setTargetId(event.target.value)}
        >
          <option value="">请选择后继概念</option>
          {concepts.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </div>
      {sourceId && targetId && (
        <>
          <div className={styles.field}>
            <label htmlFor="prerequisite-evidence">
              证据块（必须同时包含 A 与 B；服务端会定位依赖原句）
            </label>
            <select
              id="prerequisite-evidence"
              aria-label="先修证据块"
              value={evidenceId}
              disabled={disabled || evidenceLoading || evidence.length === 0}
              onChange={(event) => setEvidenceId(event.target.value)}
            >
              <option value="">
                {evidenceLoading ? '正在加载真实证据块…' : '没有可选证据块'}
              </option>
              {evidence.map((item) => (
                <option key={item.chunk_id} value={item.chunk_id}>
                  {item.page != null ? `第 ${item.page} 页 · ` : ''}
                  {item.section ? `${item.section} · ` : ''}
                  {shortQuote(item.quote)}
                </option>
              ))}
            </select>
          </div>
          {selectedEvidence && (
            <blockquote className={styles.quote}>{selectedEvidence.quote}</blockquote>
          )}
          {evidenceError && <Alert type="warning" showIcon message={evidenceError} />}
          <div className={styles.field}>
            <label htmlFor="prerequisite-confirmed">
              <input
                id="prerequisite-confirmed"
                type="checkbox"
                checked={confirmed}
                disabled={disabled}
                onChange={(event) => setConfirmed(event.target.checked)}
              />{' '}
              我已核对：原文明确表达“学习后继概念之前需要先掌握先修概念”
            </label>
            <span className={styles.hint}>
              人工确认不等于语义通过；置信度由服务端按语义判定置信度 × 证据强度计算，客户端不能自报。
            </span>
          </div>
        </>
      )}
      {submitError && <Alert type="error" showIcon message={submitError} />}
      {submitMessage && <Alert type="success" showIcon message={submitMessage} />}
      <Button
        type="primary"
        block
        loading={submitting}
        disabled={disabled || !sourceId || !targetId || !evidenceId || !confirmed}
        onClick={() => void handleSubmit()}
      >
        登记人工确认先修关系
      </Button>
      {source && target && source.id !== target.id && (
        <p className={styles.hint}>
          本次方向仅为：{source.name} → {target.name}；与页面选择顺序以外的关系不会自动建立。
        </p>
      )}
    </details>
  );
}
