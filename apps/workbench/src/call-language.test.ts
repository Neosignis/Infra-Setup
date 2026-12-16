import { describe, expect, it } from 'vitest';
import { checkedPreview, referenceFromMessage, type LanguageCapabilities, type SignPreview } from './call-language';

const result: SignPreview = { disposition: 'needs_review', reason: 'unverified_model', candidate_text: 'Hello.', translated_text: null,
  confidence: null, quality_validated: false, segments: [], demo_preview: true, validation_correct: 6, validation_examples: 24 };

describe('call language contracts', () => {
  it('rejects promoted confidence, unsupported sentences and guesses on abstention', () => {
    expect(checkedPreview(result)).toEqual(result);
    for (const patch of [{ confidence: 1 }, { quality_validated: true }, { translated_text: 'Hello.' },
      { candidate_text: 'I need help.' }, { disposition: 'abstained' }])
      expect(() => checkedPreview({ ...result, ...patch } as SignPreview)).toThrow();
  });
  it('uses the local catalog rather than peer URLs, paths or text', () => {
    const language = { text_to_sign: { available: true, catalog_version: 'pinned', assets: [{ id: 'hello', text: 'Hello.' }] } } as LanguageCapabilities;
    expect(referenceFromMessage({ asset_id: 'hello', catalog_version: 'pinned' }, language)?.asset.text).toBe('Hello.');
    for (const value of [{ asset_id: '../secret', catalog_version: 'pinned' }, { asset_id: 'hello', catalog_version: 'stale' }])
      expect(referenceFromMessage(value, language)).toBeNull();
    expect(referenceFromMessage({ asset_id: 'hello', catalog_version: 'pinned' }, null)).toBeNull();
  });
});
