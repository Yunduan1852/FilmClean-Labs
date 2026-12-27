// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Yunduan1852
//
// Core Image RAW metadata and 16-bit rendering bridge used by FilmClean Labs.
// It deliberately does not include any FilmClean detection or repair code.

#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <CoreImage/CoreImage.h>
#import <ImageIO/ImageIO.h>

static CIImage *thumbnail(NSURL *url) {
    CGImageSourceRef source = CGImageSourceCreateWithURL((__bridge CFURLRef)url, NULL);
    if (!source) return nil;
    NSDictionary *options = @{(id)kCGImageSourceCreateThumbnailWithTransform:@YES,
                              (id)kCGImageSourceThumbnailMaxPixelSize:@192};
    CGImageRef small = CGImageSourceCreateThumbnailAtIndex(source, 0,
                                                            (__bridge CFDictionaryRef)options);
    CFRelease(source);
    if (!small) return nil;
    CIImage *image = [CIImage imageWithCGImage:small];
    CGImageRelease(small);
    return image;
}

int FCRawMetadata(const char *path, char *buffer, size_t size) {
    @autoreleasepool {
        @try {
            NSURL *url = [NSURL fileURLWithFileSystemRepresentation:path
                                                         isDirectory:NO
                                                           relativeToURL:nil];
            CGImageSourceRef src = CGImageSourceCreateWithURL((__bridge CFURLRef)url, NULL);
            if (!src) return 0;
            NSDictionary *d = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(src, 0, NULL));
            CFRelease(src);
            NSDictionary *t = d[@"{TIFF}"];
            NSDictionary *e = d[@"{Exif}"];
            CIRAWFilter *raw = [CIRAWFilter filterWithImageURL:url];
            BOOL enabled = raw.isLensCorrectionEnabled;
            if (raw.isLensCorrectionSupported) raw.lensCorrectionEnabled = NO;
            NSDictionary *m = @{@"make": t[@"Make"] ?: @"",
                @"body": t[@"Model"] ?: @"",
                @"lens": e[@"LensModel"] ?: @"",
                @"focal": e[@"FocalLength"] ?: @0,
                @"equiv": e[@"FocalLenIn35mmFilm"] ?: @0,
                @"aperture": e[@"FNumber"] ?: @0,
                @"orientation": d[@"Orientation"] ?: @1,
                @"distance": e[@"SubjectDistance"] ?: @0,
                @"pixels": @(raw.nativeSize.width * raw.nativeSize.height),
                @"native": @(enabled),
                @"supported": @(raw.isLensCorrectionSupported),
                @"forced": @(raw.isLensCorrectionEnabled)};
            NSData *out = [NSJSONSerialization dataWithJSONObject:m options:0 error:NULL];
            if (!out || out.length >= size) return 0;
            memcpy(buffer, out.bytes, out.length);
            buffer[out.length] = 0;
            return 1;
        } @catch (NSException *exception) {
            return 0;
        }
    }
}

static CIImage *develop(NSURL *url, int preview, int correction) {
    if (preview) {
        CIImage *small = thumbnail(url);
        if (small) return small;
    }
    CIRAWFilter *raw = [CIRAWFilter filterWithImageURL:url];
    if (!raw) return nil;
    if (correction >= 0 && raw.isLensCorrectionSupported)
        raw.lensCorrectionEnabled = (correction == 1);
    if (correction == 0 && raw.isLensCorrectionEnabled) return nil;
    if (preview) {
        raw.draftModeEnabled = YES;
        raw.scaleFactor = MIN(1., 192. / MAX(raw.nativeSize.width, raw.nativeSize.height));
    } else {
        raw.scaleFactor = 1;
        raw.draftModeEnabled = NO;
    }
    if (raw.isSharpnessSupported) raw.sharpnessAmount = 0;
    if (raw.isLuminanceNoiseReductionSupported) raw.luminanceNoiseReductionAmount = 0;
    if (raw.isLocalToneMapSupported) raw.localToneMapAmount = 0;
    return raw.outputImage;
}

void FCFree(void *pixels) { free(pixels); }

void *FCRawRead(const char *path, int preview, int correction, int *width, int *height,
                char *err, size_t cap) {
    @autoreleasepool {
        void *pixels = NULL;
        @try {
            NSURL *url = [NSURL fileURLWithFileSystemRepresentation:path
                                                         isDirectory:NO
                                                           relativeToURL:nil];
            CIImage *image = develop(url, preview == 1, correction);
            CGRect rect = image.extent;
            if (!image || CGRectIsEmpty(rect) ||
                !(rect.size.width * rect.size.height <= 210000000)) {
                snprintf(err, cap, "macOS could not decode this RAW file (check camera support, compression and file integrity; limit 210M pixels).");
                return NULL;
            }
            *width = (int)rect.size.width;
            *height = (int)rect.size.height;
            size_t stride = (size_t)*width * 8;
            pixels = malloc(stride * *height);
            if (!pixels) {
                snprintf(err, cap, "not enough memory for RAW decode");
                return NULL;
            }
            static CIContext *ctx;
            static dispatch_once_t once;
            dispatch_once(&once, ^{
                ctx = [CIContext contextWithOptions:@{kCIContextCacheIntermediates:@NO,
                                                      kCIContextWorkingFormat:@(kCIFormatRGBAf)}];
                if (!ctx) ctx = [CIContext contextWithOptions:nil];
            });
            CIRenderDestination *dst = [[CIRenderDestination alloc] initWithBitmapData:pixels
                width:*width height:*height bytesPerRow:stride format:kCIFormatRGBA16];
            CGColorSpaceRef srgb = CGColorSpaceCreateWithName(preview == 2 ? kCGColorSpaceROMMRGB
                                                                           : kCGColorSpaceSRGB);
            if (!srgb) {
                free(pixels);
                snprintf(err, cap, "could not create colour space");
                return NULL;
            }
            dst.colorSpace = srgb;
            CGColorSpaceRelease(srgb);
            dst.flipped = YES;
            NSError *error = nil;
            CIRenderTask *task = [ctx startTaskToRender:image fromRect:rect toDestination:dst
                                               atPoint:CGPointZero error:&error];
            [task waitUntilCompletedAndReturnError:&error];
            if (task && !error) {
                uint16_t *rgba = pixels;
                for (size_t i = 0; i < stride * *height / 2; i += 4)
                    if (rgba[i] || rgba[i + 1] || rgba[i + 2]) return pixels;
                snprintf(err, cap, "RAW decode returned an empty image");
                free(pixels);
                return NULL;
            }
            snprintf(err, cap, "macOS could not render this RAW file. %s",
                     error.localizedDescription.UTF8String ?: "");
        } @catch (NSException *exception) {
            snprintf(err, cap, "RAW decode failed: %s", exception.reason.UTF8String ?: "");
        }
        free(pixels);
        return NULL;
    }
}

// Apply the same linear-light curve as the portable path, without float RGB temporaries.
void FCVignette(uint16_t *rgb, const float *gain, const float *decode,
                const uint16_t *encode, size_t count) {
    const size_t chunk = 32768;
    dispatch_apply((count + chunk - 1) / chunk,
                   dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t j) {
        size_t end = MIN(count, (j + 1) * chunk);
        for (size_t i = j * chunk; i < end; i++) {
            for (int c = 0; c < 3; c++) {
                float corrected = decode[rgb[3 * i + c]] * gain[i];
                rgb[3 * i + c] = encode[(unsigned)lrintf(fminf(corrected * 65535.f, 65535.f))];
            }
        }
    });
}

size_t FCROMMProfile(void *buffer, size_t cap) {
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceROMMRGB);
    if (!space) return 0;
    CFDataRef data = CGColorSpaceCopyICCData(space);
    CGColorSpaceRelease(space);
    if (!data) return 0;
    size_t n = CFDataGetLength(data);
    if (buffer && cap >= n) memcpy(buffer, CFDataGetBytePtr(data), n);
    CFRelease(data);
    return n;
}
