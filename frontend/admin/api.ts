/**
 * Admin API client.
 *
 * Every mutating call carries the CSRF header (FR-SEC-1's double-submit), read
 * from the deliberately-readable cookie. Centralizing it here means an endpoint
 * cannot be added later that quietly forgets it — which is exactly the bug that
 * silently 403'd every WebRTC negotiation in M2.
 *
 * The calls and their types live per area under `./api/`; this module stitches
 * them into the one `api` object every component imports (and every test mocks
 * or spies on), in the same order the single-file client declared them.
 */

import { sessionApi, appearanceApi, backupApi } from './api/session';
import { dashboardsApi, profilesApi, pluginsApi } from './api/dashboards';
import { haApi, connectionsApi, serviceConnectionsApi, frigateApi } from './api/connections';
import { setupGuideApi } from './api/setup';
import { panelsApi, fullyApi, kioskApi, ownedApi, provisioningApi, tabletApi, pairingApi, screenSoftwareApi } from './api/panels';
import { framesApi } from './api/frames';
import {
  calendarFeedApi, groupsApi, coverLimitsApi, ignoredApi, peopleApi, usersApi, roomsApi, roomWindowApi, whereApi,
} from './api/household';
import { alertsApi, rulesApi } from './api/automation';
import { automationKeysApi } from './api/automationKeys';
import { permissionsApi } from './api/permissions';
import { einkApi } from './api/eink';
import { espApi } from './api/esp';
import { alarmsApi } from './api/alarms';
import { houseRecordsApi } from './api/houseRecords';
import { musicModeApi } from './api/music';
import { statusApi } from './api/status';
import { deviceHealthApi } from './api/health';
import { featuresApi } from './api/features';
import { briefsApi } from './api/briefs';
import { activityApi } from './api/activity';
import { messagesApi } from './api/messages';
import { momentsApi } from './api/moments';
import { integrationsApi } from './api/integrations';
import { themesApi } from './api/themes';
import { packagesApi } from './api/packages';
import { customTilesApi } from './api/customTiles';
import { galleryApi } from './api/gallery';
import { systemApi } from './api/system';
import { standaloneApi } from './api/standalone';
import { byoApi } from './api/byo';
import { starterApi } from './api/starter';

export {
  SIGNED_OUT_EVENT, ApiError, StaleError, STALE_MESSAGE, isStale, ifRevision, request, requestBytes, requestForm, requestUpload,
} from './api/http';

export const api = {
  ...sessionApi,
  ...appearanceApi,
  ...dashboardsApi,
  ...profilesApi,
  ...haApi,
  ...connectionsApi,
  ...setupGuideApi,
  ...serviceConnectionsApi,
  ...panelsApi,
  ...fullyApi,
  ...kioskApi,
  ...ownedApi,
  ...tabletApi,
  ...provisioningApi,
  ...pairingApi,
  ...screenSoftwareApi,
  ...framesApi,
  ...frigateApi,
  ...pluginsApi,
  ...groupsApi,
  ...coverLimitsApi,
  ...ignoredApi,
  ...peopleApi,
  ...calendarFeedApi,
  ...usersApi,
  ...alertsApi,
  ...rulesApi,
  ...roomsApi,
  ...roomWindowApi,
  ...whereApi,
  ...backupApi,
  ...einkApi,
  ...espApi,
  ...alarmsApi,
  ...houseRecordsApi,
  ...musicModeApi,
  ...statusApi,
  ...deviceHealthApi,
  ...featuresApi,
  ...briefsApi,
  ...activityApi,
  ...messagesApi,
  ...momentsApi,
  ...integrationsApi,
  ...themesApi,
  ...packagesApi,
  ...galleryApi,
  ...customTilesApi,
  ...systemApi,
  ...standaloneApi,
  ...byoApi,
  ...starterApi,
  ...automationKeysApi,
  ...permissionsApi,
};

export type { EspBoard, EspKeyed, EspListing, EspScreen, EspSummary } from './api/esp';
export type {
  CustomTilesListing,
  InspectedTile,
  RevokeReason,
  TileProblem,
  TileSlot,
  TileVersion,
  TileWords,
} from './api/customTiles';
export type {
  EinkDisplay,
  EinkKeyed,
  EinkListing,
  EinkModel,
  EinkModelId,
  EinkRefresh,
} from './api/eink';
export type {
  Alarm,
  AlarmDefaults,
  AlarmFields,
  AlarmSound,
  AlarmsState,
  AlarmWake,
  SoundInfo,
  SoundKind,
  SoundSource,
} from './api/alarms';
export type {
  MusicAudio,
  MusicFollowSettings,
  MusicModeDiscovered,
  MusicModeRoomState,
  MusicModeSettings,
  MusicModeSettingsBody,
  MusicModeState,
  MusicPlayer,
  MusicRoomSetting,
} from './api/music';
export type { ActivityItem } from './api/activity';
export type {
  CheckId, CheckResult, DeviceHealthFleet, Diagnosis, HealthCheck, HealthError, HealthRestarts, HealthSoftware,
  HealthSource, HealthVitals, RestartHow, ScreenHealth,
} from './api/health';
export type {
  AssistantRequest, AutomationKey, AutomationKeyMade, AutomationKeys, AutomationScope, ConnectedAssistant,
  TemporaryScope,
} from './api/automationKeys';
export type {
  Assignment, DoorThing, Grant, GrantCapability, Hours, IntercomLevel, Matrix, MatrixCapability, MatrixCell, MatrixRow, MusicLevel,
  NewGrant, OverrideCapability, OverrideEffect, PermissionPerson, PermissionScreen, PermissionsConfig, PermissionsView, ProfileId,
  ProfileOptions, SceneStatus, SceneWhy, SentenceAutomation, VoiceCategory, VoiceOptions, VoiceTablet, VoiceView,
} from './api/permissions';
export type { FoundDoorbell, MomentSettings, MomentsOverview, WifiSecurity } from './api/moments';
export type {
  DeliveryPerson, Integration, IntegrationCompat, IntegrationPower, IntegrationProblem, IntegrationState, IntegrationsView,
} from './api/integrations';
export type { MessageDeliver, MessagePrivacy, MessageScreen, MessagesOverview, MessageStatus, NewMessage, SentMessage } from './api/messages';
export type { StarterChoice, StarterMade, StarterPreview, StarterState, HaveChecklist, HaveItem } from './api/starter';
export type {
  AddonUpdate, DeviceApp, HouseReport, HouseReportFeature, HouseReportMoment, HouseReportPeriod, HouseReportScreen, InstallPath, ProblemReport, ProblemReportSettings, ServerRelease, ServerUpdateState, YouTubeConfig,
  UpdateCentre, UpdateHelper, UpdatePolicy,
} from './api/system';
export type {
  Conflict, ExportResult, InstallBody, PackageSummary, PackageTile, Privacy, RoleBinding, ShareKind, ShareLicense,
  Staged, StagedFromGallery, StagedPackage, StagedTheme, TemplateEntry,
} from './api/packages';
export { isStagedTheme } from './api/packages';
export type { GalleryEntry, GalleryListing } from './api/gallery';
export type { Brief, BriefPreview, BriefSectionId, BriefTrigger, BriefTriggerKind, BriefGuardKind, ShadowEntry } from './api/briefs';
export type { AuditEntry, AdminUser, BackupExport, RestoreResult } from './api/session';
export type {
  BoardProposal,
  DashboardSummary,
  VersionSummary,
  ValidationIssue,
  DashboardValidation,
  PluginInfo,
} from './api/dashboards';
export type {
  MealieStatus,
  MusicStatus,
  WatchTarget,
  AccessConfig,
  DiscoveredHa,
  HaConnection,
  MqttStatus,
  ApiToken,
  HaHooks,
  FrigateStatus,
  OverseerrStatus,
  KeyedConnectionStatus,
  HaTestResult,
  HaStatus,
} from './api/connections';
export type { SetupStepId, SetupStepState, SetupProgress, AreaChoice, NetworkSettings, TvConnection, ProxyMapping, ProxySignIn, ProxySignInSettings, OidcEmailLink, OidcSettings, OidcSignIn, OidcTest } from './api/setup';
export type {
  ScreenPolicy,
  FullyTestResult,
  FullyHealth,
  KioskAppId,
  AdoptedKioskApp,
  KioskCapability,
  KioskAppInfo,
  KioskFound,
  KioskTestResult,
  FreeKioskAnswer,
  FreeKioskLook,
  KioskHealth,
  ScreensaverBody,
  Screensaver,
  PanelInfo,
  LastLook,
  LookingPolicy,
  BrowserReport,
  BasicFaceReport,
  PanelEvent,
  AndroidHealth,
  BatteryCareMode,
  CameraMode,
  CameraStream,
  CameraStreamUpdate,
  TabletDisplay,
  TabletVoice,
  TabletVoiceUpdate,
  TabletSpeaker,
  TabletBluetoothProxy,
  BluetoothProxyStatus,
  TabletVolume,
  TabletOrientation,
  AdbTarget,
  TabletCheck,
  DeviceOwnerCheck,
  PairWaiting,
  PairInvite,
  TabletBuild,
  ScreenWaiting,
  OneLine,
  PiSupport,
  ScreenSoftware,
  ScreenSoftwareRow,
  OsUpdatePolicy,
  PairClaim,
  PairClaimed,
  FoundScreen,
  FoundScreens,
  TextSize,
  ScreenTransform,
  StayOpen,
  ScreenNow,
  BacklightControl,
  OkToWake,
} from './api/panels';
export type {
  FitSuggestion, FitSuggestions, FitTarget, FitToScreen,
  FrameAction, FrameCorner, FrameExtras, FrameFit, FrameNight, FrameSettings, FrameState, FrameTransition,
  PhotoRules, PickAlbum, PickPage, PickPhoto, RoomPhotos, ShownNow,
} from './api/frames';
export { NO_RULES } from './api/frames';
export type {
  AccountInfo,
  BoardTemplate,
  WindowCandidate,
  RoomWindowPick,
  RoomWindowPlan,
  RoomInfo,
  BoardSource,
  WhoSeesWhat,
  PositionRange,
  CoverLimits,
  GroupInfo,
  PhotoCrop,
  CalendarFeedStatus,
  PersonInfo,
  PersonBrief,
  Commute,
  PersonWhere,
  PersonPush,
  PushWhen,
  PushChoices,
  WhereSettings,
  WhereConfidence,
  WherePerson,
  WhereNow,
  WhereTimeline,
  ShiftRotation,
  PersonWake,
} from './api/household';
export type {
  AlertSeverity,
  AlertRule,
  LiveAlert,
  RuleTriggerType,
  RuleActionType,
  RuleScopeKind,
  RuleTrigger,
  RuleCondition,
  RuleAction,
  RuleScope,
  RuleQuietHours,
  ContextRule,
  RuleEngineStatus,
  RuleTestResult,
  RuleDecision,
  CameraWatch,
  VerifyMode,
} from './api/automation';
export type { HouseStatus, ScreenKind, ScreenState, ScreenStatus, ScreenTone, StatusScreen } from './api/status';
export type {
  CompiledTheme, ContrastMove, ContrastPair, ContrastReport, StageTokens, ThemeAssignments, ThemeDetail, ThemeFile,
  ThemeScope, ThemeStage, ThemeSummary,
} from './api/themes';
export { THEME_STAGES } from './api/themes';
