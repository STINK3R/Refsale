import { useEffect, useState } from 'react';
import NotifySettings from './NotifySettings';
import PrivacyControls from './PrivacyControls';
import AvatarPicker from './AvatarPicker';
import { Link } from 'react-router-dom';
import { Loader2, Package, Crown, Truck, Gift } from 'lucide-react';
import Modal from '../ui/Modal';
import { useAppStore, useAuthStore, useNotificationStore } from '../../store';
import { updateUser } from '../../api/client';

export default function ProfileModal() {
  const { user, profileModalOpen, closeProfile, setUser } = useAuthStore();
  const coopOpen = useAppStore((s) => s.settings.kokonkoop_enabled === 'true');
  const show = useNotificationStore((s) => s.show);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [telegram, setTelegram] = useState('');
  const [password, setPassword] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!profileModalOpen || !user) return;
    setName(user.full_name || '');
    setPhone(user.phone || '');
    setEmail(user.email || '');
    setTelegram(user.telegram_username || '');
    setPassword('');
    setCurrentPassword('');
  }, [profileModalOpen, user]);

  if (!user) return null;
  // Email and password are how the account is recovered: the server asks for the current password to change them
  const needsCurrent = !!password || email.trim().toLowerCase() !== (user.email || '').trim().toLowerCase();

  const save = async () => {
    if (!name.trim()) { show('Укажите имя', 'error'); return; }
    if (password && password.length < 6) { show('Пароль — минимум 6 символов', 'error'); return; }
    if (needsCurrent && !currentPassword) { show('Введите текущий пароль', 'error'); return; }
    setSaving(true);
    const updates: { full_name: string; phone: string; email: string; telegram_username: string; password?: string; current_password?: string } = { full_name: name.trim(), phone: phone.trim(), email: email.trim(), telegram_username: telegram.trim().replace(/^@/, '') };
    if (password) updates.password = password;
    if (needsCurrent) updates.current_password = currentPassword;
    const res = await updateUser(user.id, updates);
    setSaving(false);
    if (!res.user) { show(res.error || 'Не удалось сохранить', 'error'); return; }
    setUser(res.user);
    show('Профиль сохранён');
    closeProfile();
  };

  return (
    <Modal open={profileModalOpen} onClose={closeProfile}>
      <div className="mb-6 pr-8">
        <AvatarPicker />
      </div>

      <div className="grid grid-cols-2 gap-2 mb-6">
        <Link to="/orders" onClick={closeProfile} className="btn-outline h-11 text-[13px]"><Package size={15} /> Мои заказы</Link>
        {coopOpen && <Link to="/bonuses" onClick={closeProfile} className="btn-outline h-11 text-[13px]"><Gift size={15} /> Бонусы</Link>}
        {user.is_leader && (
          <Link to="/cabinet" onClick={closeProfile} className="btn-primary h-11 text-[13px]"><Crown size={15} /> {user.is_supplier ? 'Кабинет лидера' : 'Кабинет'}</Link>
        )}
        {user.is_supplier && (
          <Link to="/supplier" onClick={closeProfile} className="btn-primary h-11 text-[13px]"><Truck size={15} /> {user.is_leader ? 'Кабинет поставщика' : 'Кабинет'}</Link>
        )}
        {!coopOpen && !user.is_leader && !user.is_supplier && <span />}
      </div>

      <NotifySettings />

      <div className="space-y-3">
        <Labeled label="Имя"><input value={name} onChange={(e) => setName(e.target.value)} className="field" /></Labeled>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Labeled label="Телефон"><input value={phone} onChange={(e) => setPhone(e.target.value)} type="tel" className="field" /></Labeled>
          <Labeled label="Telegram"><input value={telegram} onChange={(e) => setTelegram(e.target.value)} placeholder="@username" className="field" /></Labeled>
        </div>
        <Labeled label="Email"><input value={email} onChange={(e) => setEmail(e.target.value)} type="email" className="field" /></Labeled>
        <Labeled label="Новый пароль (оставьте пустым, чтобы не менять)"><input value={password} onChange={(e) => setPassword(e.target.value)} type="password" autoComplete="new-password" className="field" /></Labeled>
        {needsCurrent && (
          <Labeled label="Текущий пароль — для смены email или пароля"><input value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} type="password" autoComplete="current-password" className="field" /></Labeled>
        )}
      </div>
      <button onClick={save} disabled={saving} className="btn-primary w-full h-12 text-[15px] mt-6">
        {saving ? <Loader2 size={18} className="animate-spin" /> : 'Сохранить'}
      </button>

      <PrivacyControls />
    </Modal>
  );
}

function Labeled({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="text-[12px] text-muted mb-1.5 block">{label}</span>
      {children}
    </label>
  );
}
