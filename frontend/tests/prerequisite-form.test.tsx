/** R4 人工确认先修关系：只可选同时包含两概念的证据，明确写入方向。 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { Concept, ConceptDetail, PrerequisiteMutationResponse } from '@/types/graph';

const getConceptMock = vi.hoisted(() => vi.fn());
const createPrerequisiteMock = vi.hoisted(() => vi.fn());

vi.mock('@/api/graph', () => ({
  getConcept: getConceptMock,
  createPrerequisite: createPrerequisiteMock,
}));

import { PrerequisiteForm } from '@/components/graph/PrerequisiteForm';
import { commonEvidenceCandidates } from '@/utils/prerequisiteEvidence';

const CONCEPTS: Concept[] = [
  { id: 'cpt_a', name: '先修概念甲', normalized_name: 'a' },
  { id: 'cpt_b', name: '后继概念乙', normalized_name: 'b' },
];

function detail(conceptId: string, occurrences: ConceptDetail['occurrences']): ConceptDetail {
  return {
    id: conceptId,
    name: conceptId === 'cpt_a' ? '先修概念甲' : '后继概念乙',
    normalized_name: conceptId,
    occurrences,
  };
}

const SOURCE = detail('cpt_a', [
  { chunk_id: 'chunk-shared', page: 3, section: '第2章 > 2.1 基础', quote: '先修概念甲是后继概念乙的前置基础。' },
  { chunk_id: 'chunk-only-a', page: 1, section: '第1章', quote: '先修概念甲的独有说明。' },
]);
const TARGET = detail('cpt_b', [
  { chunk_id: 'chunk-shared', page: 3, section: '第2章 > 2.1 基础', quote: '先修概念甲是后继概念乙的前置基础。' },
  { chunk_id: 'chunk-only-b', page: 4, section: '第3章', quote: '后继概念乙的独有说明。' },
]);

beforeEach(() => {
  vi.clearAllMocks();
});

describe('人工确认先修关系表单', () => {
  it('只把同时包含两概念的 chunk 作为证据，并按 A→B 方向提交', async () => {
    getConceptMock.mockImplementation(async (id: string) => (id === 'cpt_a' ? SOURCE : TARGET));
    createPrerequisiteMock.mockResolvedValue({
      outcome: 'created',
      message: '已登记经服务端语义校验的先修关系，并绑定原句与真实证据。',
      assessment: {
        classification: 'prerequisite',
        reason_code: 'semantic_verified',
        direction: 'A_to_B',
        sentence: '先修概念甲是后继概念乙的前置基础。',
        final_confidence: 0.9,
      },
      relation: {},
    } as unknown as PrerequisiteMutationResponse);
    const changed = vi.fn();
    const user = userEvent.setup();
    render(<PrerequisiteForm concepts={CONCEPTS} onChanged={changed} />);

    expect(screen.getByText(/related_to 不会被自动推断或升级/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('先修概念'), { target: { value: 'cpt_a' } });
    fireEvent.change(screen.getByLabelText('后继概念'), { target: { value: 'cpt_b' } });

    const evidence = await screen.findByLabelText('先修证据块');
    await waitFor(() => expect(evidence).not.toBeDisabled());
    expect(screen.getAllByRole('option', { name: /先修概念甲是后继概念乙的前置基础/ })).toHaveLength(
      1,
    );
    expect(screen.queryByText(/先修概念甲的独有说明/)).not.toBeInTheDocument();
    expect(screen.queryByText(/后继概念乙的独有说明/)).not.toBeInTheDocument();
    expect(evidence).toHaveValue('chunk-shared');

    const submit = screen.getByRole('button', { name: '登记人工确认先修关系' });
    // Human confirmation is mandatory before submit; it is not a semantic pass.
    expect(submit).toBeDisabled();
    await user.click(screen.getByLabelText(/我已核对：原文明确表达/));
    expect(submit).not.toBeDisabled();
    await user.click(submit);
    await waitFor(() => expect(createPrerequisiteMock).toHaveBeenCalledTimes(1));
    expect(createPrerequisiteMock).toHaveBeenCalledWith({
      source_concept_id: 'cpt_a',
      target_concept_id: 'cpt_b',
      evidence_chunk_id: 'chunk-shared',
      human_confirmed: true,
    });
    expect(changed).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText(/已登记经服务端语义校验的先修关系/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/服务端置信度 0.900；依据原句：先修概念甲是后继概念乙的前置基础/),
    ).toBeInTheDocument();
  });

  it('没有共同证据块时明确提示且禁止提交，不自动升级 related_to', async () => {
    getConceptMock.mockImplementation(async (id: string) =>
      id === 'cpt_a'
        ? detail('cpt_a', [SOURCE.occurrences![1]!])
        : detail('cpt_b', [TARGET.occurrences![1]!]),
    );
    render(<PrerequisiteForm concepts={CONCEPTS} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('先修概念'), { target: { value: 'cpt_a' } });
    fireEvent.change(screen.getByLabelText('后继概念'), { target: { value: 'cpt_b' } });
    expect(
      await screen.findByText(/没有同时包含这两个概念的当前 READY 证据块/),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '登记人工确认先修关系' })).toBeDisabled();
    expect(createPrerequisiteMock).not.toHaveBeenCalled();
  });

  it('Mock/只读模式禁用写入且说明原因', () => {
    render(<PrerequisiteForm concepts={CONCEPTS} onChanged={vi.fn()} disabled />);
    expect(screen.getByText('Mock 样例为只读展示，不写入先修关系。')).toBeInTheDocument();
    expect(screen.getByLabelText('先修概念')).toBeDisabled();
    expect(screen.getByLabelText('后继概念')).toBeDisabled();
    expect(screen.getByRole('button', { name: '登记人工确认先修关系' })).toBeDisabled();
  });

  it('证据交集按 chunk_id 去重，不返回任一概念的独有块', () => {
    const candidates = commonEvidenceCandidates(
      [...SOURCE.occurrences!, ...SOURCE.occurrences!],
      TARGET.occurrences!,
    );
    expect(candidates.map((item) => item.chunk_id)).toEqual(['chunk-shared']);
  });
});
