import { useEffect, useState } from 'react';
import {
  ChrDetailItem,
  fmtIsoDate,
  fmtRelativeTime,
  fmtTimeRange,
  reportsApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

const Item = ({ k, v }: { k: string; v: string }) => (
  <div className="flex items-start justify-between gap-4 py-2.5 border-t border-gray-100 first:border-0">
    <span className="text-xs font-semibold text-gray-500">{k}</span>
    <span className="text-sm font-semibold text-gray-900 text-right">{v}</span>
  </div>
);

interface Props {
  navigate: (s: Screen) => void;
  sessionId: number | null;
  back: Screen;
  onSeen?: () => void;
}

export default function Remark({ navigate, sessionId, back, onSeen }: Props) {
  const [detail, setDetail] = useState<ChrDetailItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    window.scrollTo(0, 0);
    if (!sessionId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);

    reportsApi
      .getChrDetail(sessionId)
      .then(async res => {
        if (cancelled) return;
        setDetail(res);
        if (res.director_remark && res.director_remark.status !== 'seen') {
          try {
            await reportsApi.markRemarkSeen(sessionId);
            if (!cancelled) {
              setDetail(prev =>
                prev && prev.director_remark
                  ? {
                      ...prev,
                      director_remark_status: 'seen',
                      director_remark: { ...prev.director_remark, status: 'seen' },
                    }
                  : prev,
              );
              onSeen?.();
            }
          } catch {
            // Non-blocking if already seen or non-owning viewer
          }
        }
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load remark');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [sessionId, onSeen]);

  return (
    <div className="pb-6">
      <Header title="Remark" onBack={() => navigate(back)} />
      <div className="px-4 pt-4 space-y-4">
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading remark…</div>}

        {!loading && !error && !detail && (
          <div className="card text-sm text-gray-500 text-center">Remark not found.</div>
        )}

        {!loading && detail && (
          <>
            <div className="card">
              <Item k="Course" v={`${detail.course_code} · ${detail.course_name}`} />
              <Item k="Section" v={detail.section_code} />
              <Item k="Date" v={fmtIsoDate(detail.session_date, true)} />
              <Item k="Time" v={fmtTimeRange(detail.scheduled_start, detail.scheduled_end)} />
              <Item k="Venue" v={detail.venue_code} />
              {detail.held_status && <Item k="Status" v={detail.held_status} />}
            </div>

            {detail.director_remark ? (
              <div className="card">
                <div className="flex items-center justify-between gap-2 mb-3">
                  <h3 className="title-section">Remark from Director</h3>
                  <span className={`tag ${detail.director_remark.status === 'seen' ? 'tag-green' : 'tag-amber'}`}>
                    {detail.director_remark.status === 'seen' ? 'Seen' : 'Delivered'}
                  </span>
                </div>
                <p className="text-sm text-gray-900 whitespace-pre-wrap break-words">{detail.director_remark.text}</p>
                <p className="text-xs text-gray-500 font-medium mt-3">
                  {detail.director_remark.sent_by_name ? `${detail.director_remark.sent_by_name} · ` : ''}
                  {fmtRelativeTime(detail.director_remark.sent_at)}
                </p>
              </div>
            ) : (
              <div className="card text-sm text-gray-500 text-center">No Director remark recorded for this session.</div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
