import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppStateProvider } from "./state";
import { Layout } from "./components/Layout";
import { UploadPage } from "./pages/UploadPage";
import { InsightsPage } from "./pages/InsightsPage";
import { ReportPage } from "./pages/ReportPage";
import { EmptyState, Card, PageHeader } from "./components/ui";

export default function App() {
  return (
    <AppStateProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<Layout />}>
            <Route index element={<Navigate to="/upload" replace />} />
            <Route path="upload" element={<UploadPage />} />
            <Route path="insights" element={<InsightsPage />} />
            <Route path="report" element={<ReportPage />} />
            <Route path="configure" element={<Navigate to="/insights" replace />} />
            <Route path="training" element={<Navigate to="/report" replace />} />
            <Route path="results" element={<Navigate to="/report" replace />} />
            <Route path="export" element={<Navigate to="/report" replace />} />
            <Route
              path="*"
              element={
                <div className="page">
                  <PageHeader eyebrow="Not found" title="This page does not exist" />
                  <Card>
                    <EmptyState
                      title="Nothing here"
                      description="Use the navigation to upload data and build a forecast report."
                      action={
                        <a className="button primary" href="/upload">
                          Go to data upload
                        </a>
                      }
                    />
                  </Card>
                </div>
              }
            />
          </Route>
        </Routes>
      </BrowserRouter>
    </AppStateProvider>
  );
}
