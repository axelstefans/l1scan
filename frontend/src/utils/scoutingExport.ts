import { toPng, toBlob } from 'html-to-image';
import { jsPDF } from 'jspdf';
import {
  EXPORT_PNG_PIXEL_RATIO,
  EXPORT_PDF_PIXEL_RATIO,
} from '../components/scouting/scoutingConstants';

const EXPORT_MAX_CANVAS_SIDE = 16384;
const EXPORT_MAX_CANVAS_AREA = 100_000_000;
const TRANSPARENT_PIXEL_PLACEHOLDER =
  'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=';

export function resolveSafePixelRatio(
  width: number,
  height: number,
  desiredRatio: number
): number {
  if (width <= 0 || height <= 0) {
    return desiredRatio;
  }
  let pixelRatio = desiredRatio;
  if (
    width * pixelRatio > EXPORT_MAX_CANVAS_SIDE ||
    height * pixelRatio > EXPORT_MAX_CANVAS_SIDE ||
    width * pixelRatio * height * pixelRatio > EXPORT_MAX_CANVAS_AREA
  ) {
    const maxRatioSide = Math.min(EXPORT_MAX_CANVAS_SIDE / width, EXPORT_MAX_CANVAS_SIDE / height);
    const maxRatioArea = Math.sqrt(EXPORT_MAX_CANVAS_AREA / (width * height));
    pixelRatio = Math.max(1, Math.min(pixelRatio, maxRatioSide, maxRatioArea));
  }
  return pixelRatio;
}

export interface ExportScoutingOptions {
  targetElement: HTMLElement;
  playerName: string;
  teamName?: string | null;
  pixelRatio?: number;
  backgroundColor?: string;
}

export interface ExportExpandedElementSnapshot {
  element: HTMLElement;
  overflow: string;
  overflowY: string;
  maxHeight: string;
  height: string;
}

export interface ExportCursorSnapshot {
  originalTargetCursor: string;
  originalBodyCursor: string;
  expandedElements: ExportExpandedElementSnapshot[];
}

export const shouldIncludeExportNode = (node: Node): boolean => {
  if (node instanceof HTMLElement && node.classList.contains('export-ignore')) {
    return false;
  }
  return true;
};

export const prepareExportCanvas = async (
  targetElement: HTMLElement
): Promise<ExportCursorSnapshot> => {
  const expandedElements: ExportExpandedElementSnapshot[] = Array.from(
    targetElement.querySelectorAll<HTMLElement>('[data-export-expand="true"]')
  ).map((element) => ({
    element,
    overflow: element.style.overflow,
    overflowY: element.style.overflowY,
    maxHeight: element.style.maxHeight,
    height: element.style.height,
  }));

  const snapshot: ExportCursorSnapshot = {
    originalTargetCursor: targetElement.style.cursor,
    originalBodyCursor: document.body.style.cursor,
    expandedElements,
  };

  try {
    targetElement.style.cursor = 'none';
    document.body.style.cursor = 'none';
    expandedElements.forEach(({ element }) => {
      element.style.overflow = 'visible';
      element.style.overflowY = 'visible';
      element.style.maxHeight = 'none';
      element.style.height = 'auto';
    });

    await document.fonts.ready;
    await new Promise((resolve) => setTimeout(resolve, 60));

    return snapshot;
  } catch (err) {
    restoreExportCanvas(targetElement, snapshot);
    throw err;
  }
};

export const restoreExportCanvas = (
  targetElement: HTMLElement,
  snapshot: ExportCursorSnapshot
): void => {
  targetElement.style.cursor = snapshot.originalTargetCursor;
  document.body.style.cursor = snapshot.originalBodyCursor;
  snapshot.expandedElements.forEach(({ element, overflow, overflowY, maxHeight, height }) => {
    element.style.overflow = overflow;
    element.style.overflowY = overflowY;
    element.style.maxHeight = maxHeight;
    element.style.height = height;
  });
};

const sanitizeFilenamePart = (raw: string, fallback: string): string => {
  const cleaned = raw
    .replace(/[\\/:*?"<>|]/g, '')
    .trim()
    .replace(/\s+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '');
  return cleaned || fallback;
};

export const buildScoutingExportFilename = (
  playerName: string,
  teamName: string | null | undefined,
  ext: 'png' | 'pdf'
): string => {
  const cleanPlayer = sanitizeFilenamePart(playerName || '', 'Player');
  const cleanTeam = sanitizeFilenamePart(teamName || 'Liga1', 'Liga1');
  return `Scouting_Report_${cleanPlayer}_${cleanTeam}.${ext}`;
};

const triggerBlobDownload = (blob: Blob, filename: string): void => {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.download = filename;
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

export async function exportScoutingReportPNG({
  targetElement,
  playerName,
  teamName,
  pixelRatio: requestedRatio = EXPORT_PNG_PIXEL_RATIO,
  backgroundColor = '#f8fafc',
}: ExportScoutingOptions): Promise<void> {
  const snapshot = await prepareExportCanvas(targetElement);

  try {
    const captureWidth = Math.ceil(Math.max(targetElement.scrollWidth, targetElement.offsetWidth));
    const captureHeight = Math.ceil(Math.max(targetElement.scrollHeight, targetElement.offsetHeight));

    // Guard: Ensure dimensions stay within browser canvas limits (16k max side, 100MP max area)
    const pixelRatio = resolveSafePixelRatio(captureWidth, captureHeight, requestedRatio);

    const blob = await toBlob(targetElement, {
      pixelRatio,
      cacheBust: true,
      imagePlaceholder: TRANSPARENT_PIXEL_PLACEHOLDER,
      backgroundColor,
      width: captureWidth,
      height: captureHeight,
      style: {
        cursor: 'none',
        width: `${captureWidth}px`,
        minWidth: `${captureWidth}px`,
        maxWidth: `${captureWidth}px`,
        height: `${captureHeight}px`,
        minHeight: `${captureHeight}px`,
        maxHeight: `${captureHeight}px`,
        margin: '0',
        transform: 'none',
      },
      filter: shouldIncludeExportNode,
    });

    if (!blob) {
      throw new Error('Failed to generate image blob');
    }

    // Verification: decode image bitmap and confirm dimensions match expectations
    try {
      if (typeof createImageBitmap === 'function') {
        const bitmap = await createImageBitmap(blob);
        const expectedWidth = Math.round(captureWidth * pixelRatio);
        const expectedHeight = Math.round(captureHeight * pixelRatio);
        if (bitmap.width !== expectedWidth || bitmap.height !== expectedHeight) {
          console.warn(
            `[Export PNG] Bitmap dimension mismatch: captured ${bitmap.width}x${bitmap.height}, expected ${expectedWidth}x${expectedHeight}`
          );
        }
        bitmap.close();
      }
    } catch {
      // createImageBitmap verification is non-blocking
    }

    const filename = buildScoutingExportFilename(playerName, teamName, 'png');
    triggerBlobDownload(blob, filename);
  } finally {
    restoreExportCanvas(targetElement, snapshot);
  }
}

export async function exportScoutingReportPDF({
  targetElement,
  playerName,
  teamName,
  pixelRatio: requestedRatio = EXPORT_PDF_PIXEL_RATIO,
  backgroundColor = '#f8fafc',
}: ExportScoutingOptions): Promise<void> {
  const snapshot = await prepareExportCanvas(targetElement);

  try {
    const fullHeight = Math.max(
      targetElement.scrollHeight,
      targetElement.offsetHeight,
      targetElement.clientHeight
    );
    const fullWidth = Math.max(
      targetElement.scrollWidth,
      targetElement.offsetWidth,
      targetElement.clientWidth
    );
    const pixelRatio = resolveSafePixelRatio(fullWidth, fullHeight, requestedRatio);

    const dataUrl = await toPng(targetElement, {
      pixelRatio,
      cacheBust: true,
      imagePlaceholder: TRANSPARENT_PIXEL_PLACEHOLDER,
      backgroundColor,
      width: fullWidth,
      height: fullHeight,
      style: {
        cursor: 'none',
        width: `${fullWidth}px`,
        height: `${fullHeight}px`,
        maxHeight: 'none',
        overflow: 'visible',
      },
      filter: shouldIncludeExportNode,
    });

    // Calculate exact image properties from captured bitmap
    const dummyPdf = new jsPDF({ unit: 'mm' });
    const imgProps = dummyPdf.getImageProperties(dataUrl);

    // Fit 297mm width and scale height dynamically to match entire bitmap aspect ratio
    const pdfWidth = 297;
    const pdfHeight = (imgProps.height * pdfWidth) / imgProps.width;

    const pdf = new jsPDF({
      orientation: pdfHeight > pdfWidth ? 'portrait' : 'landscape',
      unit: 'mm',
      format: [pdfWidth, pdfHeight],
    });

    pdf.addImage(dataUrl, 'PNG', 0, 0, pdfWidth, pdfHeight, undefined, 'SLOW');

    const filename = buildScoutingExportFilename(playerName, teamName, 'pdf');
    pdf.save(filename);
  } finally {
    restoreExportCanvas(targetElement, snapshot);
  }
}
