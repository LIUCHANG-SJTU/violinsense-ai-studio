import { Outlet } from 'react-router-dom'
import { Footer } from './Footer'
import { ScrollToTop } from './ScrollToTop'
import { TopNav } from './TopNav'

export function Layout() {
  return (
    <div className="flex min-h-screen flex-col bg-graphite-deep">
      <ScrollToTop />
      <TopNav />
      <main className="flex flex-1 flex-col pt-20">
        <Outlet />
      </main>
      <Footer />
    </div>
  )
}
