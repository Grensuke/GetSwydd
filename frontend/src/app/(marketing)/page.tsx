import { FeaturesFaqSection } from "./FeaturesFaqSection";
import { FooterSection } from "./FooterSection";
import { JobOrbitSection } from "./JobOrbitSection";
import { LandingHero } from "./LandingHero";
import { SmoothScroll } from "./SmoothScroll";
import { StatementCapabilitiesSection } from "./StatementCapabilitiesSection";
import { StickyProjectShowcaseSection } from "./StickyProjectShowcaseSection";
import { StudentTimelineSection } from "./StudentTimelineSection";

export default function LandingPage() {
  return (
    <SmoothScroll>
      <LandingHero />
      <StickyProjectShowcaseSection />
      <StatementCapabilitiesSection />
      <StudentTimelineSection />
      <JobOrbitSection />
      <FeaturesFaqSection />
      <FooterSection />
    </SmoothScroll>
  );
}
