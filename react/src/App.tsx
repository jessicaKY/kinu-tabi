import { StaffGate } from './components/StaffAccess'
import { t, useTranslation } from './lib/i18n'
import { lazy, Suspense, Component, type ReactNode } from 'react'
import { Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { VerifiedMemberGate } from './components/VerifiedMemberGate'
import { Container, PageHeading, Notice, ButtonLink, Loading } from './components/ui'
import { Home } from './pages/Home'
import { Plans, PlanDetail } from './pages/Plans'
import { AuthPage } from './pages/Auth'
import { loadRouteModule } from './lib/routeModule'
const TryOn = lazy(() => loadRouteModule(() => import('./pages/TryOn')).then(m => ({ default: m.TryOn })))
const Booking = lazy(() => loadRouteModule(() => import('./pages/Booking')).then(m => ({ default: m.Booking })))
const BookingComplete = lazy(() => loadRouteModule(() => import('./pages/Booking')).then(m => ({ default: m.BookingComplete })))
const Looks = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.Looks })))
const Compare = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.Compare })))
const Account = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.Account })))
const Bookings = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.Bookings })))
const BookingDetail = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.BookingDetail })))
const Generations = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.Generations })))
const MCP = lazy(() => loadRouteModule(() => import('./pages/Account')).then(m => ({ default: m.MCP })))
const Admin = lazy(() => loadRouteModule(() => import('./pages/Admin')).then(m => ({ default: m.Admin })))
const Information = lazy(() => loadRouteModule(() => import('./pages/Information')).then(m => ({ default: m.Information })))
const Stores = lazy(() => loadRouteModule(() => import('./pages/Information')).then(m => ({ default: m.Stores })))
const Photography = lazy(() => loadRouteModule(() => import('./pages/Information')).then(m => ({ default: m.Photography })))
const MigrationStatus = lazy(() => loadRouteModule(() => import('./pages/Information')).then(m => ({ default: m.MigrationStatus })))

class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() { return this.state.failed ? <Container><PageHeading eyebrow="SOMETHING WENT WRONG" title={t("畫面暫時無法載入")}/><Notice>{t("請重新整理；若問題持續，請檢查服務狀態。")}</Notice><a href="/" className="underline">{t("返回首頁")}</a></Container> : this.props.children }
}

export function App() {
  const t = useTranslation()

  return <ErrorBoundary><Suspense fallback={<Container><Loading/></Container>}><Routes><Route element={<Layout/>}><Route index element={<Home/>}/><Route path="plans" element={<Plans/>}/><Route element={<VerifiedMemberGate/>}><Route path="plans/compare" element={<Compare/>}/></Route><Route path="plans/:planId" element={<PlanDetail/>}/>{t(['login','register','reset-password','verify-email'].map(path=><Route key={path} path={path} element={<AuthPage key={path}/>}/>))}<Route path="try-on" element={<TryOn/>}/><Route path="booking" element={<Booking/>}/><Route element={<VerifiedMemberGate/>}><Route path="booking/complete/:bookingNo" element={<BookingComplete/>}/><Route path="looks" element={<Looks/>}/><Route path="looks/compare" element={<Compare/>}/><Route path="account" element={<Account/>}/><Route path="account/mcp" element={<MCP/>}/><Route path="account/generations" element={<Generations/>}/><Route path="bookings" element={<Bookings/>}/><Route path="bookings/:bookingNo" element={<BookingDetail/>}/></Route><Route path="stores" element={<Stores/>}/><Route path="stores/:storeId" element={<Stores/>}/><Route path="photography" element={<Photography/>}/>{t(['guide','faq','about','contact','privacy','cancellation','terms'].map(path=><Route key={path} path={path} element={<Information key={path}/>}/>))}<Route element={<StaffGate/>}><Route path="admin" element={<Admin/>}/><Route path="admin/:section" element={<Admin/>}/><Route path="admin/:section/:recordId" element={<Admin/>}/></Route><Route element={<StaffGate admin/>}><Route path="migration" element={<MigrationStatus/>}/></Route><Route path="*" element={<Container><PageHeading eyebrow="PAGE NOT FOUND" title={t("找不到這個頁面")}/><ButtonLink to="/">{t("回首頁")}</ButtonLink></Container>}/></Route></Routes></Suspense></ErrorBoundary>
}
