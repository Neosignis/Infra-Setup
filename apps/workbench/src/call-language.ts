import type { Outcome } from './interpreter-client';

export type SignAsset = { id: string; label: string; text: string; attribution: string; license_url: string; data_card_url: string; changes: string };
export type LanguageCapabilities = {
  sign_to_text: { available: boolean; quality_validated: false; validation_correct: number; validation_examples: number; max_duration_ms: number; max_bytes: number };
  text_to_sign: { available: boolean; catalog_version: string; assets: SignAsset[]; sentence_translation_supported: false; production_renderer_approved: false };
};
export type SignReference = { catalog_version: string; asset: SignAsset };
export type SignPreview = Outcome & { demo_preview: true; validation_correct: number; validation_examples: number };
export const supportedCandidates = ['Hello.', 'Yes.', 'No.'];

export function checkedPreview(value: SignPreview): SignPreview {
  if (value.demo_preview !== true || value.quality_validated !== false || value.confidence !== null || value.translated_text !== null
    || !['needs_review', 'abstained'].includes(value.disposition)
    || (value.disposition === 'needs_review' ? !supportedCandidates.includes(value.candidate_text!) : value.candidate_text !== null))
    throw new Error('The model returned an unsupported result. Please try again.');
  return value;
}

export function referenceFromMessage(value: { catalog_version?: unknown; asset_id?: unknown }, language: LanguageCapabilities | null): SignReference | null {
  const catalog = language?.text_to_sign;
  const asset = catalog?.assets.find(a => a.id === value.asset_id);
  return catalog?.available && value.catalog_version === catalog.catalog_version && asset
    ? { catalog_version: catalog.catalog_version, asset } : null;
}
