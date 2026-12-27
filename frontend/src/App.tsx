import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ProtectedRoute } from './components/ProtectedRoute'
import { AuthProvider } from './context/AuthContext'
import { CartProvider } from './context/CartContext'
import { ThemeProvider } from './context/ThemeContext'
import { ChatPage } from './pages/ChatPage'
import { CheckoutPage } from './pages/CheckoutPage'
import { HomePage } from './pages/HomePage'
import { LandingPage } from './pages/LandingPage'
import { LoginPage } from './pages/LoginPage'
import { OnboardingPage } from './pages/OnboardingPage'
import { OrderConfirmPage } from './pages/OrderConfirmPage'
import { OrderHistoryPage } from './pages/OrderHistoryPage'
import { OrderTrackingPage } from './pages/OrderTrackingPage'
import { ProfilePage } from './pages/ProfilePage'
import { ProjectWalkthroughPage } from './pages/ProjectWalkthroughPage'
import { RestaurantDetailPage } from './pages/RestaurantDetailPage'
import { SearchPage } from './pages/SearchPage'
import { SignupPage } from './pages/SignupPage'

export function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <AuthProvider>
          <CartProvider>
            <Routes>
              {/* Full-screen guided onboarding (no navbar/footer clutter) */}
              <Route
                path="/onboarding"
                element={
                  <ProtectedRoute>
                    <OnboardingPage />
                  </ProtectedRoute>
                }
              />

              <Route element={<Layout />}>
                {/* Public pages */}
                <Route path="/" element={<LandingPage />} />
                <Route path="/project-walkthrough" element={<ProjectWalkthroughPage />} />
                <Route path="/login" element={<LoginPage />} />
                <Route path="/signup" element={<SignupPage />} />
                <Route path="/search" element={<SearchPage />} />
                <Route path="/restaurants/:id" element={<RestaurantDetailPage />} />

                {/* Authenticated pages */}
                <Route path="/discover" element={<ProtectedRoute><HomePage /></ProtectedRoute>} />
                <Route path="/home" element={<Navigate to="/discover" replace />} />
                <Route path="/chat" element={<ProtectedRoute><ChatPage /></ProtectedRoute>} />
                <Route path="/profile" element={<ProtectedRoute><ProfilePage /></ProtectedRoute>} />
                <Route path="/checkout" element={<ProtectedRoute><CheckoutPage /></ProtectedRoute>} />
                <Route path="/orders" element={<ProtectedRoute><OrderHistoryPage /></ProtectedRoute>} />
                <Route path="/orders/confirmed/:id" element={<ProtectedRoute><OrderConfirmPage /></ProtectedRoute>} />
                <Route path="/orders/:id" element={<ProtectedRoute><OrderTrackingPage /></ProtectedRoute>} />

                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </CartProvider>
        </AuthProvider>
      </BrowserRouter>
    </ThemeProvider>
  )
}

export default App
