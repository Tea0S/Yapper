/** sherpa-onnx Cohere Transcribe models (ONNX, CPU or GPU). */
export const COHERE_MODEL_DISK_MB: Record<string, number> = {
  "sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01": 2500,
};

export function cohereDiskMb(modelId: string): number {
  return COHERE_MODEL_DISK_MB[modelId] ?? 2500;
}

export const COHERE_MODEL_OPTIONS: { id: string; line: string }[] = [
  {
    id: "sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01",
    line: "Cohere Transcribe 2B — high accuracy, 14 languages",
  },
];

export const DEFAULT_COHERE_MODEL = COHERE_MODEL_OPTIONS[0]!.id;

/** Languages Cohere Transcribe requires explicitly (no auto-detect on this pack). */
export const COHERE_LANGUAGE_OPTIONS: { id: string; line: string }[] = [
  { id: "en", line: "English" },
  { id: "fr", line: "French" },
  { id: "de", line: "German" },
  { id: "es", line: "Spanish" },
  { id: "it", line: "Italian" },
  { id: "pt", line: "Portuguese" },
  { id: "nl", line: "Dutch" },
  { id: "pl", line: "Polish" },
  { id: "el", line: "Greek" },
  { id: "zh", line: "Chinese (Mandarin)" },
  { id: "ja", line: "Japanese" },
  { id: "ko", line: "Korean" },
  { id: "vi", line: "Vietnamese" },
  { id: "ar", line: "Arabic" },
];

export const DEFAULT_COHERE_LANGUAGE = "en";
