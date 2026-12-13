import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, getActiveProfileId, setActiveProfileId } from "../api/client";

const ProfileContext = createContext(null);

export function parseProfileAvatar(raw) {
  if (!raw) return { color: "#6366f1", emoji: "👤" };
  if (typeof raw === "object") return raw;
  try {
    const parsed = JSON.parse(raw);
    return {
      color: parsed.color || "#6366f1",
      emoji: parsed.emoji || "👤",
    };
  } catch {
    return { color: "#6366f1", emoji: "👤" };
  }
}

export function ProfileProvider({ authenticated, children }) {
  const [profiles, setProfiles] = useState([]);
  const [nonDefaultCount, setNonDefaultCount] = useState(0);
  const [maxFamilyProfiles, setMaxFamilyProfiles] = useState(5);
  const [activeId, setActiveId] = useState(() => getActiveProfileId());
  const [loading, setLoading] = useState(false);
  const [needsPicker, setNeedsPicker] = useState(false);
  const [pickerShownForSession, setPickerShownForSession] = useState(false);

  const refreshProfiles = useCallback(async () => {
    if (!authenticated) {
      setProfiles([]);
      setPickerShownForSession(false);
      setNeedsPicker(false);
      return [];
    }
    setLoading(true);
    try {
      const res = await api.listProfiles();
      const list = res.profiles || [];
      setProfiles(list);
      setNonDefaultCount(res.non_default_count ?? 0);
      setMaxFamilyProfiles(res.max_family_profiles ?? 5);

      const savedId = Number(getActiveProfileId());
      const matched = list.find((p) => p.id === savedId);
      const fallback = list.find((p) => p.is_default) || list[0];
      const chosen = matched || fallback;

      if (chosen) {
        setActiveId(String(chosen.id));
        setActiveProfileId(chosen.id);
      }

      if (!pickerShownForSession) {
        setPickerShownForSession(true);
        if (list.length > 1 || chosen?.is_locked) {
          setNeedsPicker(true);
        }
      }
      return list;
    } catch {
      return [];
    } finally {
      setLoading(false);
    }
  }, [authenticated, pickerShownForSession]);

  useEffect(() => {
    refreshProfiles();
  }, [authenticated]);

  const selectProfile = useCallback(
    (prof) => {
      if (!prof) return;
      setActiveId(String(prof.id));
      setActiveProfileId(prof.id);
      setNeedsPicker(false);
      window.dispatchEvent(new Event("investtrack:profile-changed"));
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
    },
    []
  );

  const unlockAndSelectProfile = useCallback(
    async (profId, pin) => {
      await api.unlockProfile(profId, pin);
      const list = await refreshProfiles();
      const unlockedProf = list.find((p) => p.id === profId);
      if (unlockedProf) {
        selectProfile(unlockedProf);
      }
      return unlockedProf;
    },
    [refreshProfiles, selectProfile]
  );

  const activeProfile =
    profiles.find((p) => String(p.id) === String(activeId)) ||
    profiles.find((p) => p.is_default) ||
    profiles[0] ||
    null;

  return (
    <ProfileContext.Provider
      value={{
        profiles,
        activeProfile,
        nonDefaultCount,
        maxFamilyProfiles,
        loading,
        needsPicker,
        setNeedsPicker,
        refreshProfiles,
        selectProfile,
        unlockAndSelectProfile,
      }}
    >
      {children}
    </ProfileContext.Provider>
  );
}

export function useProfiles() {
  return useContext(ProfileContext);
}
