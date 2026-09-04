import { ShowcasePage } from './showcase.page';

describe('ShowcasePage', () => {
  it('starts with the documented business-problem walkthrough', () => {
    const page = new ShowcasePage();

    expect(page.selectedVideoIndex()).toBe(0);
    expect(page.selectedVideo().title).toBe('Business Problem Overview');
    expect(page.videos.length).toBe(9);
    expect(page.selectedVideo().src).toContain('1drv.ms');
    expect(page.selectedVideo().mediaPath).toBe('/showcase-media/business-problem');
  });

  it('uses the 50 percent MVP target as the default value scenario', () => {
    const page = new ShowcasePage();

    expect(page.tabs.map((tab) => tab.id)).toEqual(['videos', 'value', 'features', 'architecture', 'try-it']);
    expect(page.selectedValueScenario().label).toBe('MVP Target');
    expect(page.selectedValueScenario().annualSavings).toBe('$20.3M');
    expect(page.selectedValueScenario().shortageReduction).toBe('50%');
  });

  it('updates all value levers when a scenario is selected', () => {
    const page = new ShowcasePage();

    page.setValueScenario('stretch');

    expect(page.selectedValueScenario().annualSavings).toBe('$30.4M');
    expect(page.selectedValueScenario().laborSavings).toBe('$17.4M');
    expect(page.selectedValueScenario().expediteSavings).toBe('$10.6M');
  });

  it('resets the embedded player when a new video is selected', () => {
    const page = new ShowcasePage();
    page.playSelectedVideo();
    page.handleVideoPlaybackError();

    page.selectVideo(2);

    expect(page.videoStarted()).toBeFalse();
    expect(page.videoPlaybackFailed()).toBeFalse();
    expect(page.selectedVideo().title).toBe('Fabric IQ Ontology');
  });

  it('defines an icon for every connected operating system', () => {
    const page = new ShowcasePage();
    const connectorFeature = page.features.find((feature) => feature.title === 'Connected action surface');

    expect(connectorFeature?.connectors?.length).toBe(7);
    expect(connectorFeature?.connectors?.every((connector) => Boolean(connector.icon))).toBeTrue();
  });
});