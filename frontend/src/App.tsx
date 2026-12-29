import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { BoqCalculationPage } from "./pages/BoqCalculationPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { PipelineProcessingPage } from "./pages/PipelineProcessingPage";
import { UploadConfigurePage } from "./pages/UploadConfigurePage";

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F4F7FA] text-sm font-semibold text-slate-500">
        Verifying PLANIE session...
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <ErrorBoundary>
      <AuthProvider>
        <BrowserRouter>
          <ErrorBoundary>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route
                path="/configure"
                element={
                  <ProtectedRoute>
                    <UploadConfigurePage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/projects/:projectId/processing"
                element={
                  <ProtectedRoute>
                    <PipelineProcessingPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/projects/:projectId/dashboard"
                element={
                  <ProtectedRoute>
                    <DashboardPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/projects/:projectId/boq"
                element={
                  <ProtectedRoute>
                    <BoqCalculationPage />
                  </ProtectedRoute>
                }
              />
              <Route path="*" element={<Navigate to="/configure" replace />} />
            </Routes>
          </ErrorBoundary>
        </BrowserRouter>
      </AuthProvider>
    </ErrorBoundary>
  );
};

export default App;
