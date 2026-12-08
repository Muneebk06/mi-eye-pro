import { useCallback, useEffect, useRef, useState } from 'react';
import {
  TimetableUploadHistoryItem,
  TimetableUploadResult,
  fmtIsoDate,
  timetableApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

export default function Upload({ navigate }: { navigate: (s: Screen) => void }) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<TimetableUploadResult | null>(null);
  const [history, setHistory] = useState<TimetableUploadHistoryItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [error, setError] = useState('');
  const input = useRef<HTMLInputElement>(null);

  const loadHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const list = await timetableApi.getUploads();
      setHistory(list);
    } catch {
      // non-fatal if no uploads yet
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const choose = () => input.current?.click();

  const pick = (f?: File) => {
    if (!f) return;
    setResult(null);
    setError('');
    if (!/\.xlsx?$/i.test(f.name)) {
      setSelectedFile(null);
      setError('This file type is not supported. Choose an Excel file (.xlsx or .xls).');
      return;
    }
    setSelectedFile(f);
  };

  const handleUpload = async () => {
    if (!selectedFile || uploading) return;
    setUploading(true);
    setError('');
    try {
      const res = await timetableApi.upload(selectedFile);
      setResult(res);
      setSelectedFile(null);
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not upload timetable.');
    } finally {
      setUploading(false);
    }
  };

  const latest = history[0] ?? null;

  return (
    <div className="pb-6">
      <Header title="Upload" onBack={() => navigate('adminPanel')} />
      <div className="px-4 pt-4 space-y-3">
        <input
          ref={input}
          type="file"
          accept=".xlsx,.xls"
          className="hidden"
          onChange={e => {
            pick(e.target.files?.[0]);
            e.target.value = '';
          }}
        />

        {result && (
          <div className="rounded-xl bg-green-50 border border-green-200 text-green-800 p-4 space-y-1.5">
            <div className="text-sm font-bold">Timetable uploaded: {result.uploaded_file}</div>
            <div className="text-xs font-semibold">
              {result.slots_created} recurring slot{result.slots_created === 1 ? '' : 's'} created · {result.sessions_generated} upcoming lecture session{result.sessions_generated === 1 ? '' : 's'} generated
            </div>
            {result.warnings.length > 0 && (
              <div className="mt-2 pt-2 border-t border-green-200 text-xs text-amber-800 space-y-0.5">
                <div className="font-bold">Warnings ({result.warnings.length}):</div>
                {result.warnings.slice(0, 5).map((w, idx) => (
                  <div key={idx}>• {w}</div>
                ))}
                {result.warnings.length > 5 && <div>…and {result.warnings.length - 5} more</div>}
              </div>
            )}
          </div>
        )}

        {error && (
          <div className="card border-red-200 bg-red-50 space-y-3">
            <p className="text-sm font-semibold text-red-700">{error}</p>
            <button className="btn" onClick={choose}>
              Try again
            </button>
          </div>
        )}

        {selectedFile ? (
          <div className="card space-y-3">
            <div className="min-w-0">
              <div className="text-sm font-bold text-gray-900 break-all">{selectedFile.name}</div>
              <div className="text-xs text-gray-500 mt-1">
                {(selectedFile.size / 1024).toFixed(1)} KB · Replaces active recurring timetable slots and generates upcoming 14-day sessions
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <button className="btn btn-secondary" disabled={uploading} onClick={() => setSelectedFile(null)}>
                Cancel
              </button>
              <button className="btn" disabled={uploading} onClick={handleUpload}>
                {uploading ? 'Uploading…' : 'Replace'}
              </button>
            </div>
          </div>
        ) : (
          !error && (
            <button className="btn" onClick={choose}>
              Upload Timetable (.xlsx)
            </button>
          )
        )}

        <p className="text-xs text-gray-500 text-center">
          {loadingHistory
            ? 'Loading upload history…'
            : latest
            ? `Last upload: ${fmtIsoDate(latest.uploaded_at, true)}, ${latest.upload_file_name}`
            : 'No timetable uploaded yet.'}
        </p>

        {history.length > 0 && (
          <div className="card space-y-2">
            <h3 className="label !mb-0">Upload history</h3>
            {history.map((h, i) => (
              <div
                key={`${h.upload_file_name}-${h.uploaded_at ?? i}`}
                className="flex items-start justify-between gap-2 py-2 border-t border-gray-100 first:border-0"
              >
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-gray-900 break-all">{h.upload_file_name}</div>
                  <div className="text-xs text-gray-500 mt-0.5">
                    {fmtIsoDate(h.uploaded_at, true)} · {h.slots_count} slots
                    {h.uploaded_by_name ? ` · by ${h.uploaded_by_name}` : ''}
                  </div>
                </div>
                {h.is_current && <span className="tag tag-green flex-shrink-0">Current</span>}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
