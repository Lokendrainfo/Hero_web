import React from 'react';
import { useAuth } from '../../hooks/useAuth';
import { PageHeader } from '../../components/common/PageHeader';
import { HddShotReport } from './HddShotReport';

export const BlowingReportPage = () => {
  const { selectedVendorId } = useAuth();

  return (
    <div className="screen-container">
      <PageHeader
        title="Blowing Report"
        subtitle="Unit-wise and blowing-wise optical fiber blowing telemetry, daily summary, and historical blowing output"
      />
      <HddShotReport selectedVendorId={selectedVendorId} isStandalone={true} reportMode="blowing" />
    </div>
  );
};

export default BlowingReportPage;
