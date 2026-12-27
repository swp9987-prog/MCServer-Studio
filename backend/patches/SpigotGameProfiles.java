/*
 * Copyright (c) 2021-2022 Minekube. https://minekube.com
 * MIT License — Patched addProperty() to invoke public Multimap.put() cleanly on Java 21/25 + Authlib 7.
 */
package com.minekube.connect.util;

import com.mojang.authlib.GameProfile;
import com.mojang.authlib.properties.Property;
import com.minekube.connect.api.player.bedrock.BedrockIdentityProfiles;
import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.UUID;

public final class SpigotGameProfiles {
    private SpigotGameProfiles() {
    }

    public static GameProfile fromConnectProfile(com.minekube.connect.api.player.GameProfile connectProfile) {
        connectProfile = BedrockIdentityProfiles.withoutEnvelope(connectProfile);
        GameProfile profile = newGameProfile(connectProfile);
        if (profile != null) {
            return profile;
        }

        profile = new GameProfile(connectProfile.getUniqueId(), connectProfile.getUsername());
        Object properties = properties(profile);
        for (com.minekube.connect.api.player.GameProfile.Property property : connectProfile.getProperties()) {
            addProperty(properties, null, property.getName(), authlibProperty(property));
        }
        return profile;
    }

    private static Property authlibProperty(com.minekube.connect.api.player.GameProfile.Property property) {
        String signature = property.getSignature();
        return signature == null || signature.isEmpty()
                ? new Property(property.getName(), property.getValue())
                : new Property(property.getName(), property.getValue(), signature);
    }

    private static GameProfile newGameProfile(com.minekube.connect.api.player.GameProfile connectProfile) {
        try {
            Class<?> propertyMapClass = Class.forName(
                    "com.mojang.authlib.properties.PropertyMap", false, GameProfile.class.getClassLoader());
            Constructor<GameProfile> gameProfileConstructor =
                    GameProfile.class.getConstructor(UUID.class, String.class, propertyMapClass);
            String guavaPackage = String.join(".", "com", "google", "common", "collect") + ".";
            ClassLoader classLoader = propertyMapClass.getClassLoader();
            Class<?> multimapClass = Class.forName(guavaPackage + "Multimap", false, classLoader);
            Class<?> hashMultimapClass = Class.forName(guavaPackage + "HashMultimap", false, classLoader);
            Object multimap = hashMultimapClass.getMethod("create").invoke(null);
            for (com.minekube.connect.api.player.GameProfile.Property property : connectProfile.getProperties()) {
                addProperty(multimap, multimapClass, property.getName(), authlibProperty(property));
            }

            Object propertyMap = propertyMapClass.getConstructor(multimapClass).newInstance(multimap);
            return gameProfileConstructor.newInstance(
                    connectProfile.getUniqueId(), connectProfile.getUsername(), propertyMap);
        } catch (NoSuchMethodException ignored) {
            return null;
        } catch (InvocationTargetException | InstantiationException | IllegalAccessException e) {
            throw new IllegalStateException("Failed to create GameProfile with properties", e);
        } catch (ClassNotFoundException e) {
            throw new IllegalStateException("Failed to create GameProfile properties", e);
        }
    }

    private static Object properties(GameProfile profile) {
        try {
            Method properties = GameProfile.class.getMethod("properties");
            return properties.invoke(profile);
        } catch (NoSuchMethodException ignored) {
            try {
                Method getProperties = GameProfile.class.getMethod("getProperties");
                return getProperties.invoke(profile);
            } catch (Exception e) {
                throw new IllegalStateException("Failed to get GameProfile properties", e);
            }
        } catch (Exception e) {
            throw new IllegalStateException("Failed to get GameProfile properties", e);
        }
    }

    private static void addProperty(Object properties, Class<?> publicInterface, String name, Property property) {
        try {
            Class<?> target = publicInterface != null ? publicInterface : properties.getClass();
            Method put = target.getMethod("put", Object.class, Object.class);
            if (publicInterface == null) {
                try {
                    put.setAccessible(true);
                } catch (Exception ignored) {
                }
            }
            put.invoke(properties, name, property);
        } catch (Exception e) {
            throw new IllegalStateException("Failed to add GameProfile property " + name, e);
        }
    }
}
