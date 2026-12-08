import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  ApiError,
  ApiUser,
  ScheduleSessionItem,
  StudentHistoryItem,
  TeacherTodayResponse,
  authApi,
  notificationsApi,
  scheduleApi,
  session,
} from '@/lib/api';
import { Role, Screen } from './types';

import BottomNav from './components/BottomNav';
import Login from './screens/Login';
import StudentDashboard from './screens/StudentDashboard';
import AdminDashboard from './screens/AdminDashboard';
import DirectorDashboard from './screens/DirectorDashboard';
import Timetable from './screens/Timetable';
import Notifications from './screens/Notifications';
import DisputeManagement from './screens/DisputeManagement';
import RaiseDispute from './screens/RaiseDispute';
import AdminPanel from './screens/AdminPanel';
import AdminAnalytics from './screens/AdminAnalytics';
import RegisterStudent from './screens/RegisterStudent';
import ClassArchive from './screens/ClassArchive';
import AttendanceShortage from './screens/AttendanceShortage';
import MySessionHistory from './screens/MySessionHistory';
import Reports from './screens/Reports';
import Upload from './screens/Upload';
import TeacherManagement from './screens/TeacherManagement';
import AdminManagement from './screens/AdminManagement';
import CameraManagement from './screens/CameraManagement';
import ChangePassword from './screens/ChangePassword';
import MyClasses from './screens/MyClasses';
import SwapRequest from './screens/SwapRequest';
import Reschedule from './screens/Reschedule';
import MySwaps from './screens/MySwaps';
import ClassDetail from './screens/ClassDetail';
import RemarkScreen from './screens/Remark';
import Alerts from './screens/Alerts';
import TeacherHome from './screens/TeacherHome';
import AppDrawer, { DrawerItem } from './components/AppDrawer';
import StudentManagement from './screens/StudentManagement';
import AdminAttendance from './screens/AdminAttendance';
import StudentAttendanceDetail from './screens/StudentAttendanceDetail';
import { SwapCtx } from './SwapContext';
import { Remark, RemarkCtx } from './RemarkContext';
import { ReportRow, TODAY, Swap, SwapSide } from './data';

const ALLOWED: Record<Screen, Role[]> = {
  login: ['teacher', 'student', 'admin', 'director'],
  dashboard: ['teacher', 'student', 'admin', 'director'],
  timetable: ['teacher', 'student', 'admin', 'director'],
  notifications: ['teacher', 'student', 'admin', 'director'],
  changePassword: ['teacher', 'student', 'admin', 'director'],
  disputes: ['teacher'],
  raiseDispute: ['student'],
  mySessionHistory: ['student'],
  attendanceShortage: ['teacher', 'admin', 'director'],
  reports: ['teacher', 'admin', 'director'],
  classArchive: ['teacher', 'admin', 'director'],
  adminAnalytics: ['admin'],
  adminPanel: ['admin'],
  upload: ['admin'],
  registerStudent: ['admin'],
  teacherMgmt: ['admin'],
  adminMgmt: ['admin'],
  cameraMgmt: ['admin'],
  myClasses: ['teacher'],
  swapRequest: ['teacher'],
  reschedule: ['teacher'],
  mySwaps: ['teacher'],
  chrDetail: ['director'],
  remark: ['teacher'],
  alerts: ['teacher'],
  studentMgmt: ['admin'],
  attendance: ['admin'],
  studentAttendance: ['admin'],
};

const DEFAULT_BADGES: TeacherTodayResponse['badges'] = {
  pending_disputes: 0,
  pending_swaps: 0,
  unread_notifications: 0,
  active_alerts: 0,
};

export default function App({ initialRole = null, initialScreen = 'dashboard' }: { initialRole?: Role | null; initialScreen?: Screen }) {
  const [authUser, setAuthUser] = useState<ApiUser | null>(() => (session.getToken() ? session.getUser() : null));
  const [authReady, setAuthReady] = useState<boolean>(() => !session.getToken());
  const [role, setRole] = useState<Role | null>(() => (session.getToken() ? session.getUser()?.role ?? null : null));
  const [screen, setScreen] = useState<Screen>(() => {
    const cached = session.getToken() ? session.getUser() : null;
    if (!cached) return 'login';
    return initialRole === cached.role ? initialScreen : 'dashboard';
  });

  // Live notification & teacher badge counters
  const [unreadCount, setUnreadCount] = useState(0);
  const [teacherBadges, setTeacherBadges] = useState<TeacherTodayResponse['badges']>(DEFAULT_BADGES);

  // Live navigation state (numeric IDs / API DTOs)
  const [swapTarget, setSwapTarget] = useState<ScheduleSessionItem | null>(null);
  const [rescheduleTarget, setRescheduleTarget] = useState<ScheduleSessionItem | null>(null);
  const [selectedAttendanceId, setSelectedAttendanceId] = useState<number | null>(null);
  const [disputeRecord, setDisputeRecord] = useState<StudentHistoryItem | null>(null);
  const [sessionCourseId, setSessionCourseId] = useState<number | 'all'>('all');
  const [remarkSessionId, setRemarkSessionId] = useState<number | null>(null);
  const [remarkBack, setRemarkBack] = useState<Screen>('notifications');

  // Drawer & preferences
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [pushEnabled, setPushEnabled] = useState<boolean>(() => (session.getToken() ? session.getUser()?.push_enabled ?? true : true));
  const [sessionsInit, setSessionsInit] = useState<{ tab: 'sessions' | 'disputes'; k: number }>({ tab: 'sessions', k: 0 });
  const [pwBack, setPwBack] = useState<Screen>('dashboard');

  // Temporary state retained for Admin/Director screens wired in Sprint 3B
  const [legacySwaps] = useState<Swap[]>([]);
  const [legacyRemarks, setLegacyRemarks] = useState<Remark[]>([]);
  const [attArid, setAttArid] = useState<string | null>(null);
  const [chrRow, setChrRow] = useState<ReportRow | null>(null);
  const [reportsTab, setReportsTab] = useState<'chr' | 'activity'>('chr');
  const [reportsDate, setReportsDate] = useState(TODAY);
  const chrScroll = useRef<number | null>(null);

  const refreshLiveCounters = useCallback(async (activeRole: Role | null) => {
    if (!activeRole || !session.getToken()) return;
    try {
      const feed = await notificationsApi.list({ unread_only: true });
      setUnreadCount(feed.unread_count);
    } catch {
      // ignore transient network errors
    }
    if (activeRole === 'teacher') {
      try {
        const today = await scheduleApi.getTeacherToday();
        setTeacherBadges(today.badges);
        setUnreadCount(today.badges.unread_notifications);
      } catch {
        // ignore transient network errors
      }
    }
  }, []);

  const handleBadgesChange = useCallback((badges: TeacherTodayResponse['badges']) => {
    setTeacherBadges(badges);
    setUnreadCount(badges.unread_notifications);
  }, []);

  // Legacy context callbacks kept strictly for untouched Director screens until Sprint 3B
  const legacySendSwap = (_kind: 'venue' | 'time', _iso: string, _from: SwapSide, _to: SwapSide) => {};
  const legacyReschedule = () => false;
  const legacyDecideSwap = () => {};
  const legacySendRemark = async (row: ReportRow, text: string) => {
    if (legacyRemarks.some(m => m.id === row.id)) return;
    setLegacyRemarks(p => [
      ...p,
      { id: row.id, iso: row.iso, section: row.section, code: row.code, teachers: [row.teacher], text, sentAt: Date.now(), status: 'delivered' },
    ]);
  };
  const legacyMarkSeen = (id: string) =>
    setLegacyRemarks(p => p.map(m => (m.id === id && m.status === 'delivered' ? { ...m, status: 'seen' } : m)));

  const openRemarkBySession = useCallback((sessionId: number, from: Screen) => {
    setRemarkSessionId(sessionId);
    setRemarkBack(from);
    setScreen('remark');
  }, []);

  const legacyOpenRemark = (id: string, from: Screen) => {
    const parsed = Number(id);
    if (!Number.isNaN(parsed) && parsed > 0) openRemarkBySession(parsed, from);
  };

  const openChr = (r: ReportRow) => {
    chrScroll.current = window.scrollY;
    setChrRow(r);
    setScreen('chrDetail');
  };

  useEffect(() => {
    const token = session.getToken();
    if (!token) {
      if (window.location.pathname !== '/login') {
        window.history.replaceState(null, '', '/login');
      }
      setAuthReady(true);
      return;
    }
    let cancelled = false;
    authApi
      .me()
      .then(user => {
        if (cancelled) return;
        setAuthUser(user);
        setRole(user.role);
        setPushEnabled(user.push_enabled);
        setScreen(prev => (prev === 'login' ? (initialRole === user.role ? initialScreen : 'dashboard') : prev));
        if (!window.location.pathname.startsWith('/' + user.role)) {
          window.history.replaceState(null, '', '/' + user.role);
        }
        refreshLiveCounters(user.role);
      })
      .catch(err => {
        if (cancelled) return;
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          authApi.logout();
          setAuthUser(null);
          setRole(null);
          setScreen('login');
          window.history.replaceState(null, '', '/login');
        }
      })
      .finally(() => {
        if (!cancelled) setAuthReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [initialRole, initialScreen, refreshLiveCounters]);

  const handleLogin = (user: ApiUser) => {
    setAuthUser(user);
    setRole(user.role);
    setPushEnabled(user.push_enabled);
    const targetScreen = initialRole === user.role ? initialScreen : 'dashboard';
    setScreen(targetScreen);
    window.history.replaceState(null, '', '/' + user.role);
    refreshLiveCounters(user.role);
  };

  const handleTogglePush = async () => {
    const prev = pushEnabled;
    const next = !prev;
    setPushEnabled(next);
    if (!session.getToken()) return;
    try {
      const saved = await authApi.setPushPreference(next);
      setPushEnabled(saved);
      setAuthUser(u => (u ? { ...u, push_enabled: saved } : u));
    } catch {
      setPushEnabled(prev);
    }
  };

  const logout = () => {
    authApi.logout();
    setAuthUser(null);
    setDrawerOpen(false);
    setUnreadCount(0);
    setTeacherBadges(DEFAULT_BADGES);
    window.history.replaceState(null, '', '/login');
    setRole(null);
    setScreen('login');
    setSelectedAttendanceId(null);
    setDisputeRecord(null);
    setSwapTarget(null);
    setRescheduleTarget(null);
    setRemarkSessionId(null);
  };

  const navigate = (s: Screen) => {
    if (s === 'changePassword') setPwBack(screen);
    if (s !== 'mySessionHistory' && s !== 'raiseDispute') setSessionCourseId('all');
    setScreen(s);
    if (s === 'dashboard') refreshLiveCounters(role);
  };

  const roleHome: Screen = 'dashboard';
  const current: Screen = role && ALLOWED[screen].includes(role) ? screen : role ? roleHome : 'login';

  useLayoutEffect(() => {
    if (current === 'reports' && chrScroll.current !== null) {
      window.scrollTo(0, chrScroll.current);
      chrScroll.current = null;
    }
  }, [current]);

  const openMenu = () => setDrawerOpen(true);
  const showBottomNav = role !== null && current !== 'login';

  const alertsItem = (r: Role): DrawerItem => ({
    label: 'Alerts',
    icon: 'bell',
    screen: r === 'teacher' ? 'alerts' : 'notifications',
    badge: r === 'teacher' ? teacherBadges.active_alerts : unreadCount,
  });
  const pwItem: DrawerItem = { label: 'Change Password', icon: 'lock', screen: 'changePassword' };
  const drawerItems: DrawerItem[] =
    role === 'student'
      ? [
          alertsItem('student'),
          {
            label: 'My Disputes',
            icon: 'disputes',
            screen: 'mySessionHistory',
            onSelect: () => {
              setSessionsInit(p => ({ tab: 'disputes', k: p.k + 1 }));
              setSelectedAttendanceId(null);
              setScreen('mySessionHistory');
            },
          },
          pwItem,
        ]
      : role === 'teacher'
      ? [
          alertsItem('teacher'),
          { label: 'My Swaps', icon: 'swap', screen: 'mySwaps', badge: teacherBadges.pending_swaps },
          { label: 'Reports', icon: 'reports', screen: 'reports' },
          pwItem,
        ]
      : [alertsItem(role ?? 'admin'), pwItem];

  const drawerWho: Record<Role, { name: string; line: string }> = {
    student: {
      name: authUser?.full_name ?? 'Student',
      line: [authUser?.arid_no ? `Arid No. ${authUser.arid_no}` : null, authUser?.section_code].filter(Boolean).join(' · ') || 'Student',
    },
    teacher: {
      name: authUser?.full_name ?? 'Teacher',
      line: [authUser?.employee_no ? `Employee No. ${authUser.employee_no}` : null, authUser?.department].filter(Boolean).join(' · ') || 'Teacher',
    },
    admin: {
      name: authUser?.full_name ?? 'Admin',
      line: authUser?.department ? `Admin · ${authUser.department}` : 'Admin',
    },
    director: {
      name: authUser?.full_name ?? 'Director',
      line: authUser?.department ? `Director · ${authUser.department}` : 'Director',
    },
  };

  const render = () => {
    if (!authReady && !role) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] text-sm font-semibold text-gray-500">
          Restoring session…
        </div>
      );
    }
    if (!role || current === 'login') return <Login onLogin={handleLogin} />;
    switch (current) {
      case 'dashboard':
        if (role === 'teacher') {
          return <TeacherHome navigate={navigate} onMenu={openMenu} user={authUser} onBadgesChange={handleBadgesChange} />;
        }
        if (role === 'student') {
          return (
            <StudentDashboard
              navigate={navigate}
              onMenu={openMenu}
              user={authUser}
              onOpenCourse={cid => {
                setSessionCourseId(cid);
                setSelectedAttendanceId(null);
                setScreen('mySessionHistory');
              }}
            />
          );
        }
        if (role === 'director') return <DirectorDashboard navigate={navigate} onMenu={openMenu} user={authUser} />;
        return <AdminDashboard navigate={navigate} onMenu={openMenu} user={authUser} />;

      case 'timetable':
        return <Timetable navigate={navigate} role={role} user={authUser} onMenu={role === 'student' ? openMenu : undefined} />;

      case 'notifications':
        return (
          <Notifications
            navigate={navigate}
            role={role}
            onOpenRemark={sid => openRemarkBySession(sid, 'notifications')}
            onUnreadChange={setUnreadCount}
          />
        );

      case 'disputes':
        return <DisputeManagement navigate={navigate} onMenu={openMenu} onDecided={() => refreshLiveCounters(role)} />;

      case 'raiseDispute':
        return (
          <RaiseDispute
            navigate={navigate}
            attendanceId={selectedAttendanceId}
            initialRecord={disputeRecord}
            onSubmitted={() => refreshLiveCounters(role)}
          />
        );

      case 'mySessionHistory':
        return (
          <MySessionHistory
            key={sessionsInit.k}
            initialTab={sessionsInit.tab}
            onMenu={openMenu}
            navigate={navigate}
            selectedAttendanceId={selectedAttendanceId}
            setSelectedAttendanceId={setSelectedAttendanceId}
            courseId={sessionCourseId}
            setCourseId={setSessionCourseId}
            onOpenDispute={item => {
              setSelectedAttendanceId(item.attendance_id);
              setDisputeRecord(item);
              setScreen('raiseDispute');
            }}
          />
        );

      case 'attendanceShortage':
        return <AttendanceShortage navigate={navigate} role={role} onMenu={openMenu} />;

      case 'reports':
        return (
          <Reports
            navigate={navigate}
            role={role}
            tab={reportsTab}
            setTab={setReportsTab}
            date={reportsDate}
            setDate={setReportsDate}
            onOpenChr={openChr}
            onMenu={openMenu}
          />
        );

      case 'classArchive':
        return <ClassArchive navigate={navigate} role={role} onMenu={openMenu} />;

      case 'adminAnalytics':
        return <AdminAnalytics navigate={navigate} role={role} />;
      case 'adminPanel':
        return <AdminPanel navigate={navigate} onMenu={openMenu} />;
      case 'upload':
        return <Upload navigate={navigate} />;
      case 'registerStudent':
        return <RegisterStudent navigate={navigate} />;
      case 'teacherMgmt':
        return <TeacherManagement navigate={navigate} />;
      case 'adminMgmt':
        return <AdminManagement navigate={navigate} />;
      case 'cameraMgmt':
        return <CameraManagement navigate={navigate} />;

      case 'myClasses':
        return (
          <MyClasses
            navigate={navigate}
            onMenu={openMenu}
            onSwap={sess => {
              setSwapTarget(sess);
              navigate('swapRequest');
            }}
            onReschedule={sess => {
              setRescheduleTarget(sess);
              navigate('reschedule');
            }}
          />
        );

      case 'swapRequest':
        return <SwapRequest navigate={navigate} target={swapTarget} onSwapCreated={() => refreshLiveCounters(role)} />;

      case 'reschedule':
        return <Reschedule navigate={navigate} target={rescheduleTarget} />;

      case 'mySwaps':
        return <MySwaps navigate={navigate} onSwapsChanged={() => refreshLiveCounters(role)} />;

      case 'chrDetail':
        return <ClassDetail navigate={navigate} row={chrRow} />;

      case 'remark':
        return (
          <RemarkScreen
            navigate={navigate}
            sessionId={remarkSessionId}
            back={remarkBack}
            onSeen={() => refreshLiveCounters(role)}
          />
        );

      case 'studentMgmt':
        return <StudentManagement navigate={navigate} />;
      case 'attendance':
        return (
          <AdminAttendance
            navigate={navigate}
            onMenu={openMenu}
            onOpenStudent={a => {
              setAttArid(a);
              setScreen('studentAttendance');
            }}
          />
        );
      case 'studentAttendance':
        return <StudentAttendanceDetail navigate={navigate} arid={attArid} />;

      case 'alerts':
        return <Alerts navigate={navigate} onResolved={() => refreshLiveCounters(role)} />;

      case 'changePassword':
        return <ChangePassword onBack={() => setScreen(pwBack === 'changePassword' ? 'dashboard' : pwBack)} />;

      default:
        return null;
    }
  };

  return (
    <SwapCtx.Provider value={{ swaps: legacySwaps, send: legacySendSwap, reschedule: legacyReschedule, decide: legacyDecideSwap }}>
      <RemarkCtx.Provider value={{ remarks: legacyRemarks, bell: unreadCount, send: legacySendRemark, markSeen: legacyMarkSeen, openRemark: legacyOpenRemark }}>
        <div className={role ? 'workspace signed-in' : 'workspace'}>
          <div className="flex flex-col min-h-screen">
            <div className="screen-content flex-1" data-screen={current}>
              {render()}
            </div>
            {showBottomNav && <BottomNav current={current} role={role!} navigate={navigate} />}
          </div>
          {role && (
            <AppDrawer
              open={drawerOpen}
              pushEnabled={pushEnabled}
              name={drawerWho[role].name}
              roleLine={drawerWho[role].line}
              items={drawerItems}
              onClose={() => setDrawerOpen(false)}
              onNavigate={navigate}
              onTogglePush={handleTogglePush}
              onLogout={logout}
            />
          )}
        </div>
      </RemarkCtx.Provider>
    </SwapCtx.Provider>
  );
}
